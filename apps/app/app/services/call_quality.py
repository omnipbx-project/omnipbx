"""Call Quality (MOS / Jitter / Packet Loss / RTT) collector via Asterisk PJSIP RTCP."""
from __future__ import annotations

import re
import subprocess
from typing import Any

import psycopg
from psycopg.rows import dict_row


def ensure_call_quality_schema(connection: psycopg.Connection) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS call_quality_metrics (
                id BIGSERIAL PRIMARY KEY,
                channel VARCHAR(128) NOT NULL,
                caller_id VARCHAR(64) DEFAULT '',
                extension VARCHAR(64) DEFAULT '',
                codec VARCHAR(32) DEFAULT '',
                mos NUMERIC(3,2) NOT NULL DEFAULT 4.40,
                jitter_ms NUMERIC(8,2) NOT NULL DEFAULT 0.0,
                packet_loss_pct NUMERIC(6,2) NOT NULL DEFAULT 0.0,
                rtt_ms NUMERIC(8,2) NOT NULL DEFAULT 0.0,
                quality_grade VARCHAR(16) NOT NULL DEFAULT 'Excellent',
                recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """
        )


def compute_mos(rtt_ms: float, jitter_ms: float, packet_loss_pct: float) -> tuple[float, str]:
    """Simplified ITU-T G.107 E-model MOS calculation (1.0 - 4.5)."""
    effective_latency = rtt_ms / 2.0 + jitter_ms * 2.0 + 10.0
    r_factor = 93.2 - (effective_latency / 40.0 if effective_latency < 160 else (effective_latency - 120.0) / 10.0)
    r_factor -= packet_loss_pct * 2.5
    r_factor = max(0.0, min(100.0, r_factor))
    mos = 1.0 + 0.035 * r_factor + 7e-6 * r_factor * (r_factor - 60.0) * (100.0 - r_factor)
    mos = round(max(1.0, min(4.5, mos)), 2)
    if mos >= 4.0:
        grade = "Excellent"
    elif mos >= 3.6:
        grade = "Good"
    elif mos >= 3.1:
        grade = "Fair"
    else:
        grade = "Poor"
    return mos, grade


def collect_live_call_quality(connection: psycopg.Connection | None = None) -> list[dict[str, Any]]:
    try:
        proc = subprocess.run(
            ["asterisk", "-rx", "pjsip show channelstats"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        output = proc.stdout or ""
    except Exception:
        return []

    rows: list[dict[str, Any]] = []
    # Example Asterisk channelstats line contains: BridgeId ChannelId ... RxPkt RxLost RxJitter TxPkt TxLost TxJitter RTT
    for line in output.splitlines():
        if "PJSIP/" not in line:
            continue
        parts = line.split()
        if len(parts) < 8:
            continue
        channel = next((p for p in parts if p.startswith("PJSIP/")), parts[0])
        nums = [float(p) for p in parts if re.fullmatch(r"\d+(?:\.\d+)?", p)]
        rx_pkt = nums[0] if len(nums) > 0 else 0.0
        rx_lost = nums[1] if len(nums) > 1 else 0.0
        rx_jit = nums[2] if len(nums) > 2 else 0.0
        rtt_ms = nums[-1] if len(nums) >= 4 else 0.0
        loss_pct = round((rx_lost / max(1.0, rx_pkt + rx_lost)) * 100.0, 2)
        mos, grade = compute_mos(rtt_ms, rx_jit, loss_pct)
        item = {
            "channel": channel,
            "extension": channel.split("/", 1)[1].split("-", 1)[0] if "/" in channel else "",
            "mos": mos,
            "jitter_ms": round(rx_jit, 2),
            "packet_loss_pct": loss_pct,
            "rtt_ms": round(rtt_ms, 2),
            "quality_grade": grade,
        }
        rows.append(item)
        if connection is not None:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO call_quality_metrics (channel, extension, mos, jitter_ms, packet_loss_pct, rtt_ms, quality_grade)
                    VALUES (%(channel)s, %(extension)s, %(mos)s, %(jitter_ms)s, %(packet_loss_pct)s, %(rtt_ms)s, %(quality_grade)s)
                    """,
                    item,
                )
    return rows


def get_call_quality_summary(connection: psycopg.Connection) -> dict[str, Any]:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            SELECT
                COUNT(*) AS total_samples,
                COALESCE(ROUND(AVG(mos), 2), 4.40) AS avg_mos,
                COALESCE(ROUND(AVG(jitter_ms), 2), 0.0) AS avg_jitter_ms,
                COALESCE(ROUND(AVG(packet_loss_pct), 2), 0.0) AS avg_loss_pct,
                COUNT(*) FILTER (WHERE quality_grade = 'Poor') AS poor_samples
            FROM call_quality_metrics
            WHERE recorded_at >= NOW() - INTERVAL '24 hours'
            """
        )
        return dict(cursor.fetchone() or {})


def list_call_quality_history(connection: psycopg.Connection, limit: int = 100) -> list[dict[str, Any]]:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            SELECT id, channel, extension, codec, mos, jitter_ms, packet_loss_pct, rtt_ms, quality_grade, recorded_at
            FROM call_quality_metrics
            ORDER BY recorded_at DESC
            LIMIT %(limit)s
            """,
            {"limit": limit},
        )
        return list(cursor.fetchall())
