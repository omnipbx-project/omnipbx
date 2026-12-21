@extends('layouts.app')
@section('title', __('messages.settings') . ' - CRM & OmniPBX')

@section('content')

<!-- Custom Scoped Styles for Smart Modern Settings UI -->
<style>
    .crm-settings-container {
        padding: 0 5px 25px 5px;
    }
    
    /* Page Header */
    .crm-settings-header {
        display: flex;
        justify-content: space-between;
        align-items: center;
        margin-bottom: 20px;
        flex-wrap: wrap;
        gap: 15px;
    }
    .crm-settings-header .title-area h1 {
        margin: 0;
        font-size: 24px;
        font-weight: 700;
        color: #1e293b;
        letter-spacing: -0.3px;
        display: flex;
        align-items: center;
        gap: 10px;
    }
    .crm-settings-header .title-area p {
        margin: 4px 0 0;
        font-size: 13px;
        color: #64748b;
    }
    .crm-settings-header .header-badge {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        background: #f1f5f9;
        border: 1px solid #cbd5e1;
        padding: 6px 14px;
        border-radius: 30px;
        font-size: 13px;
        font-weight: 600;
        color: #334155;
    }

    /* KPI / Stat Cards */
    .crm-stat-grid {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
        gap: 16px;
        margin-bottom: 22px;
    }
    .crm-stat-card {
        background: #ffffff;
        border-radius: 12px;
        padding: 16px 18px;
        border: 1px solid #e2e8f0;
        box-shadow: 0 2px 8px rgba(0, 0, 0, 0.04);
        display: flex;
        align-items: center;
        gap: 14px;
        transition: transform 0.2s ease, box-shadow 0.2s ease;
    }
    .crm-stat-card:hover {
        transform: translateY(-2px);
        box-shadow: 0 6px 16px rgba(0, 0, 0, 0.06);
    }
    .crm-stat-icon {
        width: 48px;
        height: 48px;
        border-radius: 10px;
        display: flex;
        align-items: center;
        justify-content: center;
        font-size: 20px;
        flex-shrink: 0;
    }
    .crm-stat-icon.blue { background: #eff6ff; color: #2563eb; }
    .crm-stat-icon.green { background: #ecfdf5; color: #059669; }
    .crm-stat-icon.purple { background: #faf5ff; color: #7c3aed; }
    .crm-stat-icon.amber { background: #fffbeb; color: #d97706; }
    .crm-stat-details h4 {
        margin: 0;
        font-size: 12px;
        font-weight: 600;
        color: #64748b;
        text-transform: uppercase;
        letter-spacing: 0.5px;
    }
    .crm-stat-details .crm-stat-value {
        font-size: 18px;
        font-weight: 700;
        color: #0f172a;
        margin-top: 2px;
    }
    .crm-stat-details .crm-stat-subtext {
        font-size: 11px;
        color: #94a3b8;
    }

    /* Modern Navigation Tabs */
    .crm-tabs-nav {
        display: flex;
        background: #f8fafc;
        border: 1px solid #e2e8f0;
        border-radius: 12px;
        padding: 6px;
        gap: 6px;
        margin-bottom: 22px;
        overflow-x: auto;
    }
    .crm-tab-link {
        flex: 1;
        min-width: 170px;
        display: flex;
        align-items: center;
        justify-content: center;
        gap: 8px;
        padding: 10px 18px;
        border-radius: 8px;
        font-size: 13px;
        font-weight: 600;
        color: #64748b;
        text-decoration: none !important;
        transition: all 0.2s cubic-bezier(0.16, 1, 0.3, 1);
        cursor: pointer;
        border: 1px solid transparent;
        white-space: nowrap;
    }
    .crm-tab-link i {
        font-size: 15px;
    }
    .crm-tab-link:hover {
        background: #f1f5f9;
        color: #1e293b;
    }
    .crm-tab-link.active {
        background: #ffffff;
        color: #2563eb;
        border-color: #cbd5e1;
        box-shadow: 0 3px 8px rgba(0, 0, 0, 0.05);
    }
    .crm-tab-link .badge {
        font-size: 11px;
        padding: 3px 8px;
        border-radius: 12px;
        background: #e2e8f0;
        color: #475569;
    }
    .crm-tab-link.active .badge {
        background: #dbeafe;
        color: #1d4ed8;
    }

    /* Card Panels */
    .crm-panel-card {
        background: #ffffff;
        border-radius: 14px;
        border: 1px solid #e2e8f0;
        box-shadow: 0 4px 16px rgba(0, 0, 0, 0.03);
        margin-bottom: 22px;
        overflow: hidden;
    }
    .crm-panel-header {
        padding: 16px 20px;
        background: #ffffff;
        border-bottom: 1px solid #f1f5f9;
        display: flex;
        justify-content: space-between;
        align-items: center;
        flex-wrap: wrap;
        gap: 12px;
    }
    .crm-panel-title {
        display: flex;
        align-items: center;
        gap: 12px;
    }
    .crm-panel-title .icon-badge {
        width: 36px;
        height: 36px;
        border-radius: 8px;
        background: #f1f5f9;
        color: #3b82f6;
        display: flex;
        align-items: center;
        justify-content: center;
        font-size: 16px;
    }
    .crm-panel-title h3 {
        margin: 0;
        font-size: 16px;
        font-weight: 700;
        color: #1e293b;
    }
    .crm-panel-title p {
        margin: 2px 0 0;
        font-size: 12px;
        color: #64748b;
    }
    .crm-panel-body {
        padding: 22px 20px;
    }

    /* Master Toggle Banner */
    .crm-banner-toggle {
        background: linear-gradient(135deg, #f8fafc 0%, #f1f5f9 100%);
        border: 1px solid #e2e8f0;
        border-radius: 12px;
        padding: 18px 20px;
        display: flex;
        justify-content: space-between;
        align-items: center;
        margin-bottom: 22px;
        flex-wrap: wrap;
        gap: 15px;
    }
    .crm-banner-toggle .toggle-info {
        display: flex;
        align-items: center;
        gap: 14px;
    }
    .crm-banner-toggle .toggle-icon {
        width: 44px;
        height: 44px;
        border-radius: 10px;
        background: #dbeafe;
        color: #2563eb;
        display: flex;
        align-items: center;
        justify-content: center;
        font-size: 20px;
    }
    .crm-banner-toggle h4 {
        margin: 0;
        font-size: 15px;
        font-weight: 700;
        color: #0f172a;
    }
    .crm-banner-toggle p {
        margin: 3px 0 0;
        font-size: 12px;
        color: #64748b;
    }

    /* Modern iOS Toggle Switch */
    .crm-switch {
        position: relative;
        display: inline-block;
        width: 48px;
        height: 26px;
        margin: 0;
        flex-shrink: 0;
    }
    .crm-switch input {
        opacity: 0;
        width: 0;
        height: 0;
    }
    .crm-slider {
        position: absolute;
        cursor: pointer;
        top: 0; left: 0; right: 0; bottom: 0;
        background-color: #cbd5e1;
        transition: .3s cubic-bezier(0.16, 1, 0.3, 1);
        border-radius: 34px;
    }
    .crm-slider:before {
        position: absolute;
        content: "";
        height: 20px;
        width: 20px;
        left: 3px;
        bottom: 3px;
        background-color: white;
        transition: .3s cubic-bezier(0.16, 1, 0.3, 1);
        border-radius: 50%;
        box-shadow: 0 2px 4px rgba(0,0,0,0.15);
    }
    .crm-switch input:checked + .crm-slider {
        background-color: #10b981;
    }
    .crm-switch input:checked + .crm-slider:before {
        transform: translateX(22px);
    }

    /* Small Switch for Table */
    .crm-switch-sm {
        width: 38px;
        height: 20px;
    }
    .crm-switch-sm .crm-slider:before {
        height: 14px;
        width: 14px;
        left: 3px;
        bottom: 3px;
    }
    .crm-switch-sm input:checked + .crm-slider:before {
        transform: translateX(18px);
    }

    /* Modern Form Controls */
    .crm-form-label {
        font-size: 12px;
        font-weight: 700;
        color: #334155;
        margin-bottom: 6px;
        display: flex;
        align-items: center;
        gap: 6px;
    }
    .crm-form-hint {
        font-size: 11px;
        color: #64748b;
        margin-top: 4px;
        line-height: 1.4;
    }
    .crm-input-group {
        position: relative;
        display: flex;
        width: 100%;
    }
    .crm-input-icon {
        position: absolute;
        left: 12px;
        top: 50%;
        transform: translateY(-50%);
        color: #94a3b8;
        font-size: 14px;
        z-index: 2;
    }
    .crm-input-with-icon {
        padding-left: 36px !important;
    }
    .crm-control {
        border-radius: 8px;
        border: 1px solid #cbd5e1;
        padding: 9px 12px;
        font-size: 13px;
        color: #1e293b;
        transition: all 0.2s ease;
        box-shadow: 0 1px 2px rgba(0,0,0,0.02);
    }
    .crm-control:focus {
        border-color: #3b82f6;
        box-shadow: 0 0 0 3px rgba(59, 130, 246, 0.15);
        outline: none;
    }

    /* 1-Input PBX Host Highlight Card */
    .crm-single-host-card {
        background: linear-gradient(135deg, #f0f7ff 0%, #e0f2fe 100%);
        border: 1.5px solid #93c5fd;
        border-radius: 12px;
        padding: 20px;
        margin-bottom: 20px;
    }
    .crm-single-host-header {
        display: flex;
        justify-content: space-between;
        align-items: center;
        margin-bottom: 12px;
        flex-wrap: wrap;
        gap: 10px;
    }
    .crm-single-host-header h4 {
        margin: 0;
        font-size: 16px;
        font-weight: 700;
        color: #0369a1;
        display: flex;
        align-items: center;
        gap: 8px;
    }
    .crm-single-host-badge {
        background: #0284c7;
        color: #ffffff;
        font-size: 11px;
        font-weight: 700;
        padding: 3px 10px;
        border-radius: 20px;
        text-transform: uppercase;
        letter-spacing: 0.5px;
    }
    .crm-host-input-container {
        display: flex;
        gap: 12px;
        align-items: stretch;
        flex-wrap: wrap;
    }
    .crm-host-input-wrap {
        flex: 1;
        min-width: 280px;
    }

    /* SSL Certificate Alert Box */
    .crm-ssl-alert {
        background: #fffbeb;
        border: 1px solid #fde68a;
        border-radius: 10px;
        padding: 14px 16px;
        margin-top: 14px;
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 14px;
        flex-wrap: wrap;
    }
    .crm-ssl-alert-info {
        display: flex;
        align-items: flex-start;
        gap: 10px;
        flex: 1;
        min-width: 250px;
    }
    .crm-ssl-alert-info i {
        color: #d97706;
        font-size: 18px;
        margin-top: 2px;
    }
    .crm-ssl-alert-info p {
        margin: 0;
        font-size: 12px;
        color: #92400e;
        line-height: 1.45;
    }
    .crm-ssl-alert-info strong {
        color: #78350f;
    }
    .crm-btn-accept-ssl {
        background: #f59e0b;
        color: #ffffff !important;
        border: none;
        border-radius: 6px;
        padding: 8px 16px;
        font-size: 12px;
        font-weight: 700;
        display: inline-flex;
        align-items: center;
        gap: 6px;
        cursor: pointer;
        white-space: nowrap;
        text-decoration: none !important;
        transition: all 0.2s;
        box-shadow: 0 2px 6px rgba(245, 158, 11, 0.3);
    }
    .crm-btn-accept-ssl:hover {
        background: #d97706;
        color: #ffffff !important;
        transform: translateY(-1px);
    }

    /* Auto-Derived Endpoints Grid */
    .crm-endpoints-grid {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
        gap: 14px;
        margin-top: 16px;
    }
    .crm-endpoint-card {
        background: #ffffff;
        border: 1px solid #e2e8f0;
        border-radius: 10px;
        padding: 14px 16px;
        box-shadow: 0 1px 3px rgba(0,0,0,0.03);
        transition: border-color 0.2s;
    }
    .crm-endpoint-card:hover {
        border-color: #cbd5e1;
    }
    .crm-endpoint-top {
        display: flex;
        justify-content: space-between;
        align-items: center;
        margin-bottom: 6px;
    }
    .crm-endpoint-title {
        font-size: 12px;
        font-weight: 700;
        color: #334155;
        display: flex;
        align-items: center;
        gap: 6px;
    }
    .crm-endpoint-tag {
        font-size: 10px;
        font-weight: 700;
        padding: 2px 6px;
        border-radius: 4px;
        background: #f1f5f9;
        color: #475569;
        text-transform: uppercase;
    }
    .crm-endpoint-tag.sip { background: #dbeafe; color: #1e40af; }
    .crm-endpoint-tag.json { background: #fef3c7; color: #92400e; }
    .crm-endpoint-tag.api { background: #dcfce7; color: #166534; }
    .crm-endpoint-url-box {
        background: #f8fafc;
        border: 1px solid #cbd5e1;
        border-radius: 6px;
        padding: 6px 10px;
        font-family: monospace;
        font-size: 12px;
        color: #0f172a;
        word-break: break-all;
        margin-bottom: 8px;
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 6px;
    }
    .crm-endpoint-url-box code {
        background: transparent;
        padding: 0;
        color: #1d4ed8;
        font-weight: 600;
    }
    .crm-btn-copy-mini {
        background: transparent;
        border: none;
        color: #64748b;
        cursor: pointer;
        padding: 2px 4px;
        font-size: 13px;
    }
    .crm-btn-copy-mini:hover {
        color: #0f172a;
    }
    .crm-endpoint-actions {
        display: flex;
        align-items: center;
        gap: 8px;
        flex-wrap: wrap;
    }

    /* Live WebSocket Test Panel */
    .crm-test-ws-box {
        margin-top: 10px;
        display: flex;
        align-items: center;
        gap: 10px;
        flex-wrap: wrap;
    }
    .crm-btn-test-ws {
        background: #f1f5f9;
        border: 1px solid #cbd5e1;
        border-radius: 8px;
        padding: 7px 14px;
        font-size: 12px;
        font-weight: 600;
        color: #334155;
        cursor: pointer;
        display: inline-flex;
        align-items: center;
        gap: 6px;
        transition: all 0.2s;
    }
    .crm-btn-test-ws:hover {
        background: #e2e8f0;
        color: #0f172a;
    }
    .crm-ws-status-badge {
        font-size: 12px;
        font-weight: 600;
        padding: 5px 12px;
        border-radius: 20px;
        display: none;
        align-items: center;
        gap: 6px;
    }
    .crm-ws-status-badge.testing { display: inline-flex; background: #fef3c7; color: #b45309; }
    .crm-ws-status-badge.online { display: inline-flex; background: #d1fae5; color: #065f46; }
    .crm-ws-status-badge.offline { display: inline-flex; background: #fee2e2; color: #991b1b; }

    /* Collapsible Reference Box */
    .crm-accordion-toggle {
        background: #f8fafc;
        border: 1px solid #e2e8f0;
        border-radius: 8px;
        padding: 12px 16px;
        width: 100%;
        text-align: left;
        font-size: 13px;
        font-weight: 600;
        color: #334155;
        cursor: pointer;
        display: flex;
        justify-content: space-between;
        align-items: center;
        margin-top: 15px;
    }
    .crm-accordion-toggle:hover {
        background: #f1f5f9;
    }
    .crm-accordion-body {
        display: none;
        background: #1e293b;
        color: #e2e8f0;
        border-radius: 8px;
        padding: 16px;
        font-family: monospace;
        font-size: 12px;
        line-height: 1.6;
        margin-top: 8px;
        position: relative;
    }
    .crm-accordion-body pre {
        background: transparent;
        border: none;
        color: inherit;
        padding: 0;
        margin: 0;
    }

    /* Extension Presets Chips */
    .ext-preset-container {
        display: flex;
        align-items: center;
        gap: 4px;
        margin-top: 4px;
        flex-wrap: wrap;
    }
    .ext-chip {
        background: #f1f5f9;
        color: #334155;
        border: 1px solid #cbd5e1;
        border-radius: 4px;
        padding: 2px 6px;
        font-size: 10px;
        font-weight: 600;
        cursor: pointer;
        transition: all 0.15s;
    }
    .ext-chip:hover {
        background: #2563eb;
        color: #ffffff;
        border-color: #2563eb;
    }

    /* Filter & Search Bar for User Extensions */
    .crm-table-toolbar {
        display: flex;
        justify-content: space-between;
        align-items: center;
        flex-wrap: wrap;
        gap: 12px;
        margin-bottom: 16px;
    }
    .crm-search-box {
        position: relative;
        min-width: 280px;
        flex: 1;
        max-width: 400px;
    }
    .crm-search-box input {
        border-radius: 20px;
        padding-left: 36px;
        font-size: 13px;
    }
    .crm-filter-pills {
        display: flex;
        gap: 6px;
        flex-wrap: wrap;
    }
    .crm-filter-pill {
        background: #f1f5f9;
        border: 1px solid #cbd5e1;
        border-radius: 20px;
        padding: 5px 12px;
        font-size: 12px;
        font-weight: 600;
        color: #475569;
        cursor: pointer;
        transition: all 0.2s;
    }
    .crm-filter-pill:hover, .crm-filter-pill.active {
        background: #2563eb;
        color: #ffffff;
        border-color: #2563eb;
    }

    /* Modern Table Styling */
    .crm-modern-table {
        margin-bottom: 0;
        border-collapse: separate;
        border-spacing: 0;
        width: 100%;
    }
    .crm-modern-table thead th {
        background: #f8fafc;
        border-bottom: 2px solid #e2e8f0;
        color: #475569;
        font-size: 12px;
        font-weight: 700;
        text-transform: uppercase;
        letter-spacing: 0.5px;
        padding: 12px 14px;
        vertical-align: middle;
    }
    .crm-modern-table tbody tr {
        transition: background-color 0.15s ease;
    }
    .crm-modern-table tbody tr:hover {
        background-color: #f8fafc;
    }
    .crm-modern-table tbody td {
        padding: 12px 14px;
        vertical-align: middle;
        border-top: 1px solid #f1f5f9;
        font-size: 13px;
    }
    .crm-user-cell {
        display: flex;
        align-items: center;
        gap: 10px;
    }
    .crm-user-avatar {
        width: 36px;
        height: 36px;
        border-radius: 50%;
        background: #e0e7ff;
        color: #4338ca;
        font-weight: 700;
        display: flex;
        align-items: center;
        justify-content: center;
        font-size: 13px;
        flex-shrink: 0;
    }
    .crm-user-meta strong {
        display: block;
        color: #0f172a;
        font-size: 13px;
    }
    .crm-user-meta small {
        color: #64748b;
        font-size: 11px;
    }

    /* Footer / Sticky Save Bar */
    .crm-save-bar {
        background: #ffffff;
        border: 1px solid #e2e8f0;
        border-radius: 12px;
        padding: 14px 20px;
        box-shadow: 0 4px 12px rgba(0, 0, 0, 0.05);
        display: flex;
        justify-content: space-between;
        align-items: center;
        margin-top: 20px;
        flex-wrap: wrap;
        gap: 12px;
    }
    .crm-save-bar .status-hint {
        color: #64748b;
        font-size: 13px;
    }
    .crm-btn-primary {
        background: linear-gradient(135deg, #2563eb, #1d4ed8);
        border: none;
        color: #ffffff;
        padding: 9px 24px;
        border-radius: 8px;
        font-size: 13px;
        font-weight: 600;
        cursor: pointer;
        display: inline-flex;
        align-items: center;
        gap: 8px;
        box-shadow: 0 2px 6px rgba(37, 99, 235, 0.25);
        transition: all 0.2s;
    }
    .crm-btn-primary:hover {
        background: linear-gradient(135deg, #1d4ed8, #1e40af);
        transform: translateY(-1px);
        box-shadow: 0 4px 10px rgba(37, 99, 235, 0.35);
        color: #ffffff;
    }

    .crm-btn-save-row {
        background: #ffffff;
        border: 1px solid #cbd5e1;
        border-radius: 6px;
        padding: 5px 12px;
        font-size: 12px;
        font-weight: 600;
        color: #2563eb;
        cursor: pointer;
        transition: all 0.2s;
        display: inline-flex;
        align-items: center;
        gap: 5px;
    }
    .crm-btn-save-row:hover {
        background: #eff6ff;
        border-color: #93c5fd;
    }
</style>

<div class="crm-settings-container">

    <!-- Top Page Header -->
    <div class="crm-settings-header">
        <div class="title-area">
            <h1><i class="fas fa-sliders-h text-primary"></i> CRM & OmniPBX Telephony Settings</h1>
            <p>Configure single-input PBX connectivity, manage user extensions, and customize automated CRM telephony workflows.</p>
        </div>
        <div class="header-badge">
            <i class="fas fa-shield-alt text-success"></i> Administrator Control
        </div>
    </div>

    <!-- Quick Stat Overview Cards -->
    @php
        $totalUsers = $users->count();
        $configuredExtCount = $users->filter(function($u) { return !empty($u->pbx_extension); })->count();
        $phoneEnabledCount = $users->filter(function($u) { return !empty($u->pbx_phone_enabled); })->count();
        $isWebphoneEnabled = !isset($crm_settings['enable_webphone']) || !empty($crm_settings['enable_webphone']);

        // Resolve default server host
        $serverHost = $crm_settings['omnipbx_server_host'] ?? '';
        if (empty($serverHost) && !empty($crm_settings['omnipbx_wss_url'])) {
            $parsed = parse_url($crm_settings['omnipbx_wss_url']);
            if (!empty($parsed['host'])) {
                $serverHost = $parsed['host'] . (!empty($parsed['port']) ? ':' . $parsed['port'] : '');
            }
        }
        if (empty($serverHost)) {
            $serverHost = '192.168.8.53:8444';
        }

        $sipDomain = $crm_settings['omnipbx_sip_domain'] ?? explode(':', $serverHost)[0];
        $voiceWsUrl = $crm_settings['omnipbx_wss_url'] ?? ('wss://' . $serverHost . '/ws');
        $crmWsUrl = $crm_settings['omnipbx_crm_wss_url'] ?? ('wss://' . $serverHost . '/ws/crm');
    @endphp
    <div class="crm-stat-grid">
        <div class="crm-stat-card">
            <div class="crm-stat-icon green">
                <i class="fas fa-phone-volume"></i>
            </div>
            <div class="crm-stat-details">
                <h4>Webphone Service</h4>
                <div class="crm-stat-value">
                    <span class="label {{ $isWebphoneEnabled ? 'label-success' : 'label-default' }}" style="font-size: 13px;">
                        {{ $isWebphoneEnabled ? 'Active (Enabled)' : 'Disabled' }}
                    </span>
                </div>
                <div class="crm-stat-subtext">{{ !empty($voiceWsUrl) ? 'WSS Linked' : 'Needs WSS Server' }}</div>
            </div>
        </div>

        <div class="crm-stat-card">
            <div class="crm-stat-icon blue">
                <i class="fas fa-network-wired"></i>
            </div>
            <div class="crm-stat-details">
                <h4>OmniPBX Server Host</h4>
                <div class="crm-stat-value" id="stat-pbx-host" style="font-size: 14px; font-weight: 700; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 170px;">
                    {{ $serverHost }}
                </div>
                <div class="crm-stat-subtext">SIP Realm: <span id="stat-sip-realm">{{ $sipDomain }}</span></div>
            </div>
        </div>

        <div class="crm-stat-card">
            <div class="crm-stat-icon purple">
                <i class="fas fa-id-badge"></i>
            </div>
            <div class="crm-stat-details">
                <h4>Assigned Extensions</h4>
                <div class="crm-stat-value">{{ $configuredExtCount }} / {{ $totalUsers }}</div>
                <div class="crm-stat-subtext">{{ $totalUsers - $configuredExtCount }} unassigned agents</div>
            </div>
        </div>

        <div class="crm-stat-card">
            <div class="crm-stat-icon amber">
                <i class="fas fa-headset"></i>
            </div>
            <div class="crm-stat-details">
                <h4>Webphone Agents</h4>
                <div class="crm-stat-value">{{ $phoneEnabledCount }} Active</div>
                <div class="crm-stat-subtext">Authorized CRM callers</div>
            </div>
        </div>
    </div>

    <!-- Navigation Tabs Bar -->
    <div class="crm-tabs-nav">
        <a class="crm-tab-link active" data-tab="tab-webphone">
            <i class="fas fa-server"></i> PBX Server & Webphone
        </a>
        <a class="crm-tab-link" data-tab="tab-agents">
            <i class="fas fa-users-cog"></i> Agent Extensions & Routing
            <span class="badge">{{ $configuredExtCount }}/{{ $totalUsers }}</span>
        </a>
        <a class="crm-tab-link" data-tab="tab-workflows">
            <i class="fas fa-cogs"></i> Workflows & Automations
        </a>
    </div>

    <!-- ========================================== -->
    <!-- TAB 1: PBX Server & In-Page Webphone       -->
    <!-- ========================================== -->
    <div class="crm-tab-content active" id="tab-webphone">
        {!! Form::open(['url' => action([\Modules\Crm\Http\Controllers\CrmSettingsController::class, 'updateSettings']), 'method' => 'post', 'id' => 'crm_server_settings_form']) !!}
        
        <!-- Webphone Master Enable Banner -->
        <div class="crm-banner-toggle">
            <div class="toggle-info">
                <div class="toggle-icon">
                    <i class="fas fa-phone-alt"></i>
                </div>
                <div>
                    <h4>Enable In-Page Webphone (SIP over WebRTC)</h4>
                    <p>When active, authorized CRM agents can make and receive calls directly inside the CRM top navbar.</p>
                </div>
            </div>
            <div>
                <label class="crm-switch">
                    <input type="checkbox" name="enable_webphone" value="1" id="crm_enable_webphone_toggle" {{ !empty($crm_settings['enable_webphone']) ? 'checked' : '' }}>
                    <span class="crm-slider"></span>
                </label>
            </div>
        </div>

        <!-- 1-INPUT PBX SERVER CONFIGURATION CARD -->
        <div class="crm-panel-card">
            <div class="crm-panel-header">
                <div class="crm-panel-title">
                    <div class="icon-badge"><i class="fas fa-satellite-dish"></i></div>
                    <div>
                        <h3>OmniPBX Server Connection</h3>
                        <p>Input your OmniPBX host address once. Voice WebSocket, CRM Events stream, and SIP Realm are generated automatically.</p>
                    </div>
                </div>
            </div>
            <div class="crm-panel-body">
                
                <!-- PRIMARY SINGLE INPUT BOX -->
                <div class="crm-single-host-card">
                    <div class="crm-single-host-header">
                        <h4><i class="fas fa-broadcast-tower"></i> OmniPBX Host & Port (Input 1 Time)</h4>
                        <span class="crm-single-host-badge"><i class="fas fa-bolt"></i> Auto-Configures All Endpoints</span>
                    </div>

                    <div class="crm-host-input-container">
                        <div class="crm-host-input-wrap">
                            <label class="crm-form-label" for="omnipbx_server_host" style="color: #0369a1;">
                                <i class="fas fa-server"></i> PBX Server IP Address & Port (or Domain) <span class="text-danger">*</span>
                            </label>
                            <div class="crm-input-group">
                                <i class="fas fa-network-wired crm-input-icon" style="color: #0284c7;"></i>
                                <input type="text" 
                                       name="omnipbx_server_host" 
                                       id="omnipbx_server_host" 
                                       class="form-control crm-control crm-input-with-icon" 
                                       style="font-size: 15px; font-weight: 700; color: #0c4a6e; height: 44px; border-color: #7dd3fc;"
                                       value="{{ $serverHost }}" 
                                       placeholder="192.168.8.53:8444 or pbx.yourdomain.com" 
                                       autocomplete="off" 
                                       required>
                            </div>
                            <div class="crm-form-hint" style="color: #0369a1;">
                                Default public port is <strong>8444</strong> (OmniPBX Caddy HTTPS/WSS proxy) or <strong>443</strong> for production domains.
                            </div>
                        </div>
                    </div>

                    <!-- Browser Self-Signed SSL Certificate Helper -->
                    <div class="crm-ssl-alert" id="ssl-certificate-alert">
                        <div class="crm-ssl-alert-info">
                            <i class="fas fa-exclamation-triangle"></i>
                            <div>
                                <strong>Important Browser Security Requirement (Self-Signed SSL):</strong>
                                <p>If connecting over LAN IP (e.g. <code>192.168.8.53:8444</code>), modern browsers silently block WebSockets until you trust the certificate. Click the button to open OmniPBX once and approve <em>"Proceed (unsafe)"</em>.</p>
                            </div>
                        </div>
                        <a href="https://{{ $serverHost }}" target="_blank" class="crm-btn-accept-ssl" id="btn-accept-ssl">
                            <i class="fas fa-external-link-alt"></i> Open OmniPBX & Accept SSL
                        </a>
                    </div>
                </div>

                <!-- AUTO-DERIVED ENDPOINTS PREVIEW -->
                <h4 style="font-size: 13px; font-weight: 700; color: #475569; text-transform: uppercase; letter-spacing: 0.5px; margin: 20px 0 10px 0;">
                    <i class="fas fa-link text-primary"></i> Generated OmniPBX Telephony Endpoints
                </h4>

                <div class="crm-endpoints-grid">
                    <!-- 1. Voice Webphone WebSocket -->
                    <div class="crm-endpoint-card">
                        <div class="crm-endpoint-top">
                            <div class="crm-endpoint-title">
                                <i class="fas fa-phone text-success"></i> Webphone Voice WebSocket
                            </div>
                            <span class="crm-endpoint-tag sip">SIP / WSS</span>
                        </div>
                        <div class="crm-endpoint-url-box">
                            <code id="preview-voice-wss">{{ $voiceWsUrl }}</code>
                            <button type="button" class="crm-btn-copy-mini btn-copy-endpoint" data-target="#preview-voice-wss" title="Copy URL">
                                <i class="far fa-copy"></i>
                            </button>
                        </div>
                        <small class="text-muted" style="display: block; margin-bottom: 8px;">Subprotocol: <code>sip</code> (Used by JsSIP / SIP.js for calls)</small>
                        <div class="crm-endpoint-actions">
                            <button type="button" class="crm-btn-test-ws" id="btn-test-voice-ws">
                                <i class="fas fa-plug text-primary"></i> Test Voice WSS
                            </button>
                            <span class="crm-ws-status-badge testing" id="badge-voice-testing">
                                <i class="fas fa-spinner fa-spin"></i> Testing...
                            </span>
                            <span class="crm-ws-status-badge online" id="badge-voice-online">
                                <i class="fas fa-check-circle"></i> Online
                            </span>
                            <span class="crm-ws-status-badge offline" id="badge-voice-offline">
                                <i class="fas fa-times-circle"></i> Failed
                            </span>
                        </div>
                    </div>

                    <!-- 2. CRM Live Events Stream -->
                    <div class="crm-endpoint-card">
                        <div class="crm-endpoint-top">
                            <div class="crm-endpoint-title">
                                <i class="fas fa-bolt text-warning"></i> CRM Telephony Live Events
                            </div>
                            <span class="crm-endpoint-tag json">JSON / WSS</span>
                        </div>
                        <div class="crm-endpoint-url-box">
                            <code id="preview-crm-wss">{{ $crmWsUrl }}</code>
                            <button type="button" class="crm-btn-copy-mini btn-copy-endpoint" data-target="#preview-crm-wss" title="Copy URL">
                                <i class="far fa-copy"></i>
                            </button>
                        </div>
                        <small class="text-muted" style="display: block; margin-bottom: 8px;">Receives JSON <code>call_event</code> messages (such as <code>call.ringing</code>, <code>call.answered</code>, and <code>call.hangup</code>), plus heartbeat frames. CRM must store/deduplicate events and match caller numbers to customers.</small>
                        <div class="crm-endpoint-actions">
                            <button type="button" class="crm-btn-test-ws" id="btn-test-crm-ws">
                                <i class="fas fa-stream text-warning"></i> Test CRM Stream
                            </button>
                            <span class="crm-ws-status-badge testing" id="badge-crm-testing">
                                <i class="fas fa-spinner fa-spin"></i> Testing...
                            </span>
                            <span class="crm-ws-status-badge online" id="badge-crm-online">
                                <i class="fas fa-check-circle"></i> Online
                            </span>
                            <span class="crm-ws-status-badge offline" id="badge-crm-offline">
                                <i class="fas fa-times-circle"></i> Failed
                            </span>
                        </div>
                    </div>

                    <!-- 3. SIP Domain / Realm -->
                    <div class="crm-endpoint-card">
                        <div class="crm-endpoint-top">
                            <div class="crm-endpoint-title">
                                <i class="fas fa-globe text-info"></i> PBX SIP Realm / Domain
                            </div>
                            <span class="crm-endpoint-tag">SIP REALM</span>
                        </div>
                        <div class="crm-endpoint-url-box">
                            <code id="preview-sip-domain">{{ $sipDomain }}</code>
                            <button type="button" class="crm-btn-copy-mini btn-copy-endpoint" data-target="#preview-sip-domain" title="Copy Domain">
                                <i class="far fa-copy"></i>
                            </button>
                        </div>
                        <small class="text-muted" style="display: block;">Asterisk PJSIP Realm used for user agent authentication</small>
                    </div>

                    <!-- 4. REST API Endpoint -->
                    <div class="crm-endpoint-card">
                        <div class="crm-endpoint-top">
                            <div class="crm-endpoint-title">
                                <i class="fas fa-code text-primary"></i> OmniPBX REST API Base
                            </div>
                            <span class="crm-endpoint-tag api">REST / HTTPS</span>
                        </div>
                        <div class="crm-endpoint-url-box">
                            <code id="preview-rest-api">https://{{ $serverHost }}/crm-api</code>
                            <button type="button" class="crm-btn-copy-mini btn-copy-endpoint" data-target="#preview-rest-api" title="Copy URL">
                                <i class="far fa-copy"></i>
                            </button>
                        </div>
                        <small class="text-muted" style="display: block;">Click-to-call, call logs, recording downloads, auto-provision</small>
                    </div>
                </div>

                <!-- API Key & Webhook Secret -->
                <div class="row" style="margin-top: 22px;">
                    <div class="col-md-6">
                        <div class="form-group">
                            <label class="crm-form-label" for="omnipbx_webhook_key">
                                <i class="fas fa-key text-warning"></i> OmniPBX CRM API Key (`X-API-Key`)
                            </label>
                            <div class="crm-input-group">
                                <i class="fas fa-shield-alt crm-input-icon"></i>
                                {!! Form::text('omnipbx_webhook_key', $crm_settings['omnipbx_webhook_key'] ?? '', [
                                    'class' => 'form-control crm-control crm-input-with-icon',
                                    'id' => 'omnipbx_webhook_key',
                                    'placeholder' => 'Enter API Key from OmniPBX CRM Integration tab'
                                ]) !!}
                                <button type="button" class="crm-btn-copy" id="btn-copy-webhook-key" title="Copy Secret Key">
                                    <i class="far fa-copy"></i> Copy
                                </button>
                            </div>
                            <div class="crm-form-hint">
                                Use the API key from the enabled <strong>OmniPBX &rarr; CRM Integration</strong> connection. This key authenticates the CRM WebSocket and that connection's push delivery. OmniPBX's <code>/crm-api/*</code> pull endpoints currently use the separate global API key configured in OmniPBX, so verify that key with the PBX administrator before enabling pull/sync features.
                            </div>
                        </div>
                    </div>

                    <div class="col-md-6">
                        <div class="form-group">
                            <label class="crm-form-label" for="omnipbx_stun_server">
                                <i class="fas fa-route text-muted"></i> STUN Server URL (WebRTC NAT Traversal)
                            </label>
                            <div class="crm-input-group">
                                <i class="fas fa-server crm-input-icon"></i>
                                {!! Form::text('omnipbx_stun_server', $crm_settings['omnipbx_stun_server'] ?? 'stun:stun.l.google.com:19302', [
                                    'class' => 'form-control crm-control crm-input-with-icon',
                                    'id' => 'omnipbx_stun_server',
                                    'placeholder' => 'stun:stun.l.google.com:19302'
                                ]) !!}
                            </div>
                            <div class="crm-form-hint">
                                Resolves public IP for WebRTC audio packets. Default Google STUN works for standard NAT networks.
                            </div>
                        </div>
                    </div>
                </div>

                <!-- OmniPBX Receiver URLs for Push Backup -->
                <div class="row" style="margin-top: 10px;">
                    <div class="col-md-6">
                        <div style="background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 8px; padding: 12px 14px;">
                            <div style="font-size: 11px; font-weight: 700; color: #475569; text-transform: uppercase;">
                                <i class="fas fa-arrow-down text-primary"></i> Call-log Receiver URL (JSON POST)
                            </div>
                            <div style="display: flex; align-items: center; justify-content: space-between; margin-top: 5px; gap: 8px;">
                                <code id="crm-calllog-url" style="color: #2563eb; font-weight: 600; font-size: 12px; word-break: break-all;">{{ url('/api/crm/call-logs') }}</code>
                                <button type="button" class="btn btn-xs btn-default btn-copy-endpoint" data-target="#crm-calllog-url" title="Copy URL">
                                    <i class="far fa-copy"></i> Copy
                                </button>
                            </div>
                            <small class="text-muted" style="display: block; margin-top: 4px;">Paste into OmniPBX &rarr; CRM Integration &rarr; Call-log receiver URL</small>
                        </div>
                    </div>
                    <div class="col-md-6">
                        <div style="background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 8px; padding: 12px 14px;">
                            <div style="font-size: 11px; font-weight: 700; color: #475569; text-transform: uppercase;">
                                <i class="fas fa-phone-slash text-danger"></i> Callback Receiver URL (JSON POST)
                            </div>
                            <div style="display: flex; align-items: center; justify-content: space-between; margin-top: 5px; gap: 8px;">
                                <code id="crm-callback-url" style="color: #dc2626; font-weight: 600; font-size: 12px; word-break: break-all;">{{ url('/api/crm/callbacks') }}</code>
                                <button type="button" class="btn btn-xs btn-default btn-copy-endpoint" data-target="#crm-callback-url" title="Copy URL">
                                    <i class="far fa-copy"></i> Copy
                                </button>
                            </div>
                            <small class="text-muted" style="display: block; margin-top: 4px;">Paste into OmniPBX &rarr; CRM Integration &rarr; Callback receiver URL</small>
                        </div>
                    </div>
                </div>

                <!-- Collapsible Advanced Manual Overrides -->
                <div style="margin-top: 20px;">
                    <button type="button" class="crm-accordion-toggle" id="btn-toggle-advanced-overrides">
                        <span><i class="fas fa-sliders-h text-muted"></i> Advanced Connection Parameters & Manual Overrides</span>
                        <i class="fas fa-chevron-down" id="overrides-toggle-icon"></i>
                    </button>
                    <div id="advanced-overrides-body" style="display: none; padding-top: 15px;">
                        <div class="row">
                            <div class="col-md-4">
                                <div class="form-group">
                                    <label class="crm-form-label" for="omnipbx_wss_url">Voice WSS URL (Override)</label>
                                    {!! Form::text('omnipbx_wss_url', $voiceWsUrl, [
                                        'class' => 'form-control crm-control',
                                        'id' => 'omnipbx_wss_url'
                                    ]) !!}
                                    <div class="crm-form-hint">Auto-filled from Host address.</div>
                                </div>
                            </div>
                            <div class="col-md-4">
                                <div class="form-group">
                                    <label class="crm-form-label" for="omnipbx_crm_wss_url">CRM Events WSS URL (Override)</label>
                                    {!! Form::text('omnipbx_crm_wss_url', $crmWsUrl, [
                                        'class' => 'form-control crm-control',
                                        'id' => 'omnipbx_crm_wss_url'
                                    ]) !!}
                                    <div class="crm-form-hint">Auto-filled from Host address.</div>
                                </div>
                            </div>
                            <div class="col-md-4">
                                <div class="form-group">
                                    <label class="crm-form-label" for="omnipbx_sip_domain">SIP Realm / Domain (Override)</label>
                                    {!! Form::text('omnipbx_sip_domain', $sipDomain, [
                                        'class' => 'form-control crm-control',
                                        'id' => 'omnipbx_sip_domain'
                                    ]) !!}
                                    <div class="crm-form-hint">Auto-filled from Host address.</div>
                                </div>
                            </div>
                        </div>

                        <!-- TURN Relay Settings -->
                        <div class="row" style="margin-top: 10px;">
                            <div class="col-md-4">
                                <div class="form-group">
                                    <label class="crm-form-label" for="omnipbx_turn_server">TURN Server URL (Optional)</label>
                                    {!! Form::text('omnipbx_turn_server', $crm_settings['omnipbx_turn_server'] ?? '', [
                                        'class' => 'form-control crm-control',
                                        'placeholder' => 'turn:192.168.8.53:3478'
                                    ]) !!}
                                </div>
                            </div>
                            <div class="col-md-4">
                                <div class="form-group">
                                    <label class="crm-form-label" for="omnipbx_turn_username">TURN Username</label>
                                    {!! Form::text('omnipbx_turn_username', $crm_settings['omnipbx_turn_username'] ?? '', [
                                        'class' => 'form-control crm-control',
                                        'placeholder' => 'turn_user'
                                    ]) !!}
                                </div>
                            </div>
                            <div class="col-md-4">
                                <div class="form-group">
                                    <label class="crm-form-label" for="omnipbx_turn_credential">TURN Credential / Secret</label>
                                    <div class="input-group input-group-sm">
                                        {!! Form::password('omnipbx_turn_credential', [
                                            'class' => 'form-control crm-control',
                                            'id' => 'omnipbx_turn_credential',
                                            'value' => $crm_settings['omnipbx_turn_credential'] ?? '',
                                            'placeholder' => 'turn_secret'
                                        ]) !!}
                                        <span class="input-group-btn">
                                            <button type="button" class="btn btn-default btn-toggle-turn-pass" style="height: 38px; border-radius: 0 8px 8px 0;">
                                                <i class="far fa-eye"></i>
                                            </button>
                                        </span>
                                    </div>
                                </div>
                            </div>
                        </div>
                    </div>
                </div>

                <!-- Asterisk Reference Helper -->
                <button type="button" class="crm-accordion-toggle" id="btn-toggle-asterisk-guide" style="margin-top: 12px;">
                    <span><i class="fas fa-terminal text-primary"></i> OmniPBX Architecture & Port Reference</span>
                    <i class="fas fa-chevron-down" id="guide-toggle-icon"></i>
                </button>
                <div class="crm-accordion-body" id="asterisk-guide-body">
<pre>; OmniPBX Architectural Connection Reference
; -------------------------------------------------------------
; 1. Public HTTPS & WebSocket Port: 8444 (Handled by Caddy Reverse Proxy)
;    - Webphone SIP WebSocket:  wss://192.168.8.53:8444/ws
;    - CRM Event Live Stream:   wss://192.168.8.53:8444/ws/crm?api_key=YOUR_KEY
;    - REST API Endpoints:      https://192.168.8.53:8444/crm-api/...
;
; Note: Asterisk port 8089 is internal and proxied automatically by Caddy.
; Always point browser webphones to port 8444, NEVER directly to 8089.</pre>
                </div>
            </div>
        </div>

        <!-- Sticky Save Button for Tab 1 -->
        <div class="crm-save-bar">
            <div class="status-hint">
                <i class="fas fa-info-circle text-info"></i> Changes apply immediately to all active CRM telephony sessions.
            </div>
            <button type="submit" class="crm-btn-primary">
                <i class="fas fa-save"></i> Save PBX Server Configuration
            </button>
        </div>
        {!! Form::close() !!}
    </div>

    <!-- ========================================== -->
    <!-- TAB 2: Agent Extensions & Routing          -->
    <!-- ========================================== -->
    <div class="crm-tab-content" id="tab-agents" style="display: none;">
        <div class="crm-panel-card">
            <div class="crm-panel-header">
                <div class="crm-panel-title">
                    <div class="icon-badge"><i class="fas fa-users-cog"></i></div>
                    <div>
                        <h3>User-Wise PBX Extension & Webphone Routing</h3>
                        <p>Assign extensions (e.g. 101, 102) and passwords. SIP username automatically matches the extension.</p>
                    </div>
                </div>
            </div>

            <div class="crm-panel-body">
                <!-- Search & Filters Toolbar -->
                <div class="crm-table-toolbar">
                    <div class="crm-search-box">
                        <i class="fas fa-search crm-input-icon"></i>
                        <input type="text" id="crm-user-search-input" class="form-control crm-control crm-input-with-icon" placeholder="Search agent name, username, or extension..." autocomplete="off">
                    </div>
                    <div class="crm-filter-pills">
                        <button type="button" class="crm-filter-pill active" data-filter="all">All ({{ $totalUsers }})</button>
                        <button type="button" class="crm-filter-pill" data-filter="assigned">Assigned ({{ $configuredExtCount }})</button>
                        <button type="button" class="crm-filter-pill" data-filter="unassigned">Unassigned ({{ $totalUsers - $configuredExtCount }})</button>
                        <button type="button" class="crm-filter-pill" data-filter="enabled">Phone Active ({{ $phoneEnabledCount }})</button>
                    </div>
                    <div class="crm-bulk-actions" style="display: flex; gap: 8px;">
                        <button type="button" class="btn btn-sm btn-info" id="btn-autofill-common-exts" title="Sequentially assign 101, 102, 103... to unassigned users">
                            <i class="fas fa-magic"></i> Auto-Fill (101, 102...)
                        </button>
                        <button type="button" class="btn btn-sm btn-default" id="btn-toggle-all-phones" title="Toggle phone access for all visible users">
                            <i class="fas fa-toggle-on text-success"></i> Enable All Phones
                        </button>
                    </div>
                </div>

                <!-- Extensions Table -->
                {!! Form::open(['url' => action([\Modules\Crm\Http\Controllers\WebphoneController::class, 'updateBulkUserExtensions']), 'method' => 'post', 'id' => 'bulk_user_extensions_form']) !!}
                <div class="table-responsive" style="border: 1px solid #e2e8f0; border-radius: 10px; overflow: hidden;">
                    <table class="crm-modern-table" id="crm_user_extensions_table">
                        <thead>
                            <tr>
                                <th style="width: 30%;">Agent / User</th>
                                <th style="width: 25%;">Extension (e.g. 101, 102)</th>
                                <th style="width: 25%;">Extension Password (SIP Secret)</th>
                                <th style="width: 10%; text-align: center;">Webphone Active</th>
                                <th style="width: 10%; text-align: center;">Quick Action</th>
                            </tr>
                        </thead>
                        <tbody>
                            @forelse($users as $u)
                                @php
                                    $hasExt = !empty($u->pbx_extension);
                                    $isPhoneOn = !empty($u->pbx_phone_enabled ?? true);
                                    $initials = strtoupper(substr($u->first_name ?: '', 0, 1) . substr($u->last_name ?: '', 0, 1));
                                    if (empty($initials)) $initials = 'U';
                                    $sipUser = $u->pbx_sip_username ?: $u->pbx_extension;
                                @endphp
                                <tr class="crm-user-row" 
                                    id="user-ext-row-{{ $u->id }}" 
                                    data-user-id="{{ $u->id }}"
                                    data-assigned="{{ $hasExt ? 'true' : 'false' }}"
                                    data-enabled="{{ $isPhoneOn ? 'true' : 'false' }}"
                                    data-search="{{ strtolower($u->first_name . ' ' . $u->last_name . ' ' . $u->username . ' ' . $u->email . ' ' . $u->pbx_extension) }}">
                                    <td>
                                        <div class="crm-user-cell">
                                            <div class="crm-user-avatar">{{ $initials }}</div>
                                            <div class="crm-user-meta">
                                                <strong>{{ $u->first_name }} {{ $u->last_name }}</strong>
                                                <small><i class="far fa-user"></i> {{ $u->username }} &bull; {{ $u->email ?: 'No email' }}</small>
                                            </div>
                                        </div>
                                    </td>
                                    <td>
                                        <div class="crm-input-group">
                                            <i class="fas fa-hashtag crm-input-icon"></i>
                                            <input type="text" 
                                                   name="user_extensions[{{ $u->id }}][extension]" 
                                                   class="form-control crm-control crm-input-with-icon input-sm user-ext-input" 
                                                   value="{{ $u->pbx_extension }}" 
                                                   placeholder="e.g. 101" 
                                                   autocomplete="off">
                                        </div>
                                        <!-- Hidden SIP username auto-synced with extension to preserve backend compatibility -->
                                        <input type="hidden" 
                                               name="user_extensions[{{ $u->id }}][sip_username]" 
                                               class="user-sip-user-input" 
                                               value="{{ $sipUser }}">
                                        
                                        <!-- Quick helper pills for 101, 102, 103, 104, 105 -->
                                        <div class="ext-preset-container">
                                            <span class="text-muted" style="font-size: 10px;">Quick:</span>
                                            <span class="ext-chip" data-ext="101">101</span>
                                            <span class="ext-chip" data-ext="102">102</span>
                                            <span class="ext-chip" data-ext="103">103</span>
                                            <span class="ext-chip" data-ext="104">104</span>
                                            <span class="ext-chip" data-ext="105">105</span>
                                            <small class="text-muted" style="margin-left: 4px;">(SIP User: <span class="ext-sync-label">{{ $sipUser ?: 'Same as Ext' }}</span>)</small>
                                        </div>
                                    </td>
                                    <td>
                                        <div class="input-group input-group-sm" style="width: 100%;">
                                            <input type="password" 
                                                   name="user_extensions[{{ $u->id }}][sip_password]" 
                                                   class="form-control crm-control user-sip-pass-input" 
                                                   value="{{ $u->pbx_sip_password }}" 
                                                   placeholder="SIP Secret Password" 
                                                   autocomplete="new-password">
                                            <span class="input-group-btn">
                                                <button type="button" class="btn btn-default btn-toggle-pass" title="Show/Hide Password" style="height: 30px; border-radius: 0 6px 6px 0;">
                                                    <i class="far fa-eye"></i>
                                                </button>
                                            </span>
                                        </div>
                                    </td>
                                    <td class="text-center">
                                        <label class="crm-switch crm-switch-sm" title="Enable Webphone access for this agent">
                                            <input type="checkbox" 
                                                   name="user_extensions[{{ $u->id }}][phone_enabled]" 
                                                   value="1" 
                                                   class="user-phone-enabled-input" 
                                                   {{ $isPhoneOn ? 'checked' : '' }}>
                                            <span class="crm-slider"></span>
                                        </label>
                                    </td>
                                    <td class="text-center">
                                        <button type="button" class="crm-btn-save-row btn-save-user-ext" data-user-id="{{ $u->id }}" title="Save settings for this user">
                                            <i class="fas fa-check"></i> Save
                                        </button>
                                    </td>
                                </tr>
                            @empty
                                <tr>
                                    <td colspan="5" class="text-center text-muted" style="padding: 30px;">
                                        <i class="fas fa-users-slash fa-2x" style="color: #cbd5e1; margin-bottom: 8px;"></i>
                                        <p>No active users available for extension assignment.</p>
                                    </td>
                                </tr>
                            @endforelse
                            <tr id="crm-no-search-results" style="display: none;">
                                <td colspan="5" class="text-center text-muted" style="padding: 25px;">
                                    <i class="fas fa-search fa-2x" style="color: #cbd5e1; margin-bottom: 8px;"></i>
                                    <p>No users matched your search criteria.</p>
                                </td>
                            </tr>
                        </tbody>
                    </table>
                </div>

                <!-- Sticky Table Footer with Save All -->
                <div class="crm-save-bar">
                    <div class="status-hint">
                        <i class="fas fa-lightbulb text-warning"></i> Tip: Use the inline <strong>Save</strong> button for single agent updates, or click <strong>Save All User Extensions</strong> below.
                    </div>
                    <button type="submit" class="crm-btn-primary">
                        <i class="fas fa-save"></i> Save All User Extensions
                    </button>
                </div>
                {!! Form::close() !!}
            </div>
        </div>
    </div>

    <!-- ========================================== -->
    <!-- TAB 3: Workflows & Automations             -->
    <!-- ========================================== -->
    <div class="crm-tab-content" id="tab-workflows" style="display: none;">
        {!! Form::open(['url' => action([\Modules\Crm\Http\Controllers\CrmSettingsController::class, 'updateSettings']), 'method' => 'post', 'id' => 'crm_workflow_settings_form']) !!}
        
        <!-- Order Request Settings Card -->
        <div class="crm-panel-card">
            <div class="crm-panel-header">
                <div class="crm-panel-title">
                    <div class="icon-badge"><i class="fas fa-shopping-basket"></i></div>
                    <div>
                        <h3>Order Request Workflow</h3>
                        <p>Control customer self-service or agent-assisted order request collection and invoice numbering.</p>
                    </div>
                </div>
            </div>
            <div class="crm-panel-body">
                <div class="row">
                    <div class="col-md-6">
                        <div class="crm-banner-toggle" style="margin-bottom: 15px;">
                            <div class="toggle-info">
                                <div class="toggle-icon" style="background: #ecfdf5; color: #059669;">
                                    <i class="fas fa-receipt"></i>
                                </div>
                                <div>
                                    <h4>Enable Order Request Module</h4>
                                    <p>Allows agents and leads to create draft product orders for approval.</p>
                                </div>
                            </div>
                            <div>
                                <label class="crm-switch">
                                    {!! Form::checkbox('enable_order_request', 1, !empty($crm_settings['enable_order_request']), ['class' => 'crm-workflow-toggle']) !!}
                                    <span class="crm-slider"></span>
                                </label>
                            </div>
                        </div>
                    </div>

                    <div class="col-md-6">
                        <div class="form-group">
                            <label class="crm-form-label" for="order_request_prefix">
                                <i class="fas fa-tag text-primary"></i> Order Request Reference Prefix
                            </label>
                            <div class="crm-input-group">
                                <i class="fas fa-barcode crm-input-icon"></i>
                                {!! Form::text('order_request_prefix', $crm_settings['order_request_prefix'] ?? null, [
                                    'class' => 'form-control crm-control crm-input-with-icon',
                                    'id' => 'order_request_prefix',
                                    'placeholder' => 'e.g. OR-'
                                ]) !!}
                            </div>
                            <div class="crm-form-hint">
                                Reference prefix prepended to all new order request records (e.g. <code><span id="prefix-preview">{{ $crm_settings['order_request_prefix'] ?? 'OR' }}</span>-0001</code>).
                            </div>
                        </div>
                    </div>
                </div>
            </div>
        </div>

        <!-- Therapy Follow-up Automations Card -->
        <div class="crm-panel-card">
            <div class="crm-panel-header">
                <div class="crm-panel-title">
                    <div class="icon-badge"><i class="fas fa-user-clock"></i></div>
                    <div>
                        <h3>Therapy Follow-up Reminder Rules</h3>
                        <p>Automatically generate CRM customer contact reminders when specific clinical therapies are prescribed.</p>
                    </div>
                </div>
            </div>
            <div class="crm-panel-body">
                <div class="row">
                    <div class="col-md-12">
                        <div class="form-group">
                            <label class="crm-form-label" for="therapy_followup_products">
                                <i class="fas fa-stethoscope text-primary"></i> Target Therapies for Automated Follow-up:
                            </label>
                            <p class="crm-form-hint" style="margin-bottom: 12px;">
                                <i class="fas fa-info-circle text-info"></i> Select which prescribed therapies trigger CRM follow-up tasks. If no specific therapy is selected, reminders will automatically be scheduled for all prescribed therapies.
                            </p>
                            {!! Form::select('therapy_followup_products[]', $therapies, $crm_settings['therapy_followup_products'] ?? [], [
                                'class' => 'form-control select2',
                                'multiple' => 'multiple',
                                'id' => 'therapy_followup_products',
                                'style' => 'width: 100%;'
                            ]) !!}
                        </div>
                    </div>
                </div>
            </div>
        </div>

        <!-- Save Button for Workflows -->
        <div class="crm-save-bar">
            <div class="status-hint">
                <i class="fas fa-check-double text-success"></i> Settings apply automatically to new order requests and therapy prescriptions.
            </div>
            <button type="submit" class="crm-btn-primary">
                <i class="fas fa-save"></i> Save Workflow Automations
            </button>
        </div>
        {!! Form::close() !!}
    </div>

</div>

@stop

@section('javascript')
<script type="text/javascript">
    $(document).ready(function() {
        // Initialize Select2 for therapy follow-up products
        if ($.fn.select2) {
            $('#therapy_followup_products').select2({
                placeholder: 'Select Therapies to generate follow-up reminders...',
                allowClear: true,
                width: '100%'
            });
        }

        // ==========================================
        // 1. Single PBX Host Input Auto-Derivation
        // ==========================================
        function cleanHostInput(val) {
            val = (val || '').trim();
            // Remove protocol if user pasted http://, https://, ws://, wss://
            val = val.replace(/^(https?:\/\/|wss?:\/\/)/i, '');
            // Remove trailing slashes and paths
            val = val.split('/')[0].trim();
            return val;
        }

        function updateDerivedEndpoints() {
            var rawInput = $('#omnipbx_server_host').val();
            var hostWithPort = cleanHostInput(rawInput);

            if (!hostWithPort) {
                hostWithPort = '192.168.8.53:8444';
            }

            // Derive host without port for SIP realm
            var domainOnly = hostWithPort.split(':')[0];

            // Build URLs
            var voiceWs = 'wss://' + hostWithPort + '/ws';
            var crmWs = 'wss://' + hostWithPort + '/ws/crm';
            var restApi = 'https://' + hostWithPort + '/crm-api';
            var httpsUrl = 'https://' + hostWithPort;

            // Update UI preview badges
            $('#preview-voice-wss').text(voiceWs);
            $('#preview-crm-wss').text(crmWs);
            $('#preview-sip-domain').text(domainOnly);
            $('#preview-rest-api').text(restApi);

            // Update stat cards
            $('#stat-pbx-host').text(hostWithPort);
            $('#stat-sip-realm').text(domainOnly);

            // Update SSL Accept Link
            $('#btn-accept-ssl').attr('href', httpsUrl);

            // Update hidden/advanced form fields
            $('#omnipbx_wss_url').val(voiceWs);
            $('#omnipbx_crm_wss_url').val(crmWs);
            $('#omnipbx_sip_domain').val(domainOnly);
        }

        // Trigger derivation on user typing in the single host field
        $('#omnipbx_server_host').on('input change blur', function() {
            updateDerivedEndpoints();
        });

        // ==========================================
        // 2. Tab Navigation with URL Hash Persistence
        // ==========================================
        function activateTab(tabId) {
            $('.crm-tab-link').removeClass('active');
            $('.crm-tab-link[data-tab="' + tabId + '"]').addClass('active');
            $('.crm-tab-content').hide();
            $('#' + tabId).fadeIn(150);
            window.location.hash = tabId;
        }

        $('.crm-tab-link').on('click', function(e) {
            e.preventDefault();
            var targetTab = $(this).data('tab');
            activateTab(targetTab);
        });

        // Load tab from URL Hash on page load if present
        if (window.location.hash) {
            var hash = window.location.hash.substring(1);
            if ($('#' + hash).length) {
                activateTab(hash);
            }
        }

        // ==========================================
        // 3. Accordions (Advanced & Guide)
        // ==========================================
        $('#btn-toggle-advanced-overrides').on('click', function() {
            var body = $('#advanced-overrides-body');
            var icon = $('#overrides-toggle-icon');
            body.slideToggle(200, function() {
                if (body.is(':visible')) {
                    icon.removeClass('fa-chevron-down').addClass('fa-chevron-up');
                } else {
                    icon.removeClass('fa-chevron-up').addClass('fa-chevron-down');
                }
            });
        });

        $('#btn-toggle-asterisk-guide').on('click', function() {
            var body = $('#asterisk-guide-body');
            var icon = $('#guide-toggle-icon');
            body.slideToggle(200, function() {
                if (body.is(':visible')) {
                    icon.removeClass('fa-chevron-down').addClass('fa-chevron-up');
                } else {
                    icon.removeClass('fa-chevron-up').addClass('fa-chevron-down');
                }
            });
        });

        // ==========================================
        // 4. Password Visibility Toggles
        // ==========================================
        $(document).on('click', '.btn-toggle-pass', function() {
            var input = $(this).closest('.input-group').find('.user-sip-pass-input');
            var icon = $(this).find('i');
            if (input.attr('type') === 'password') {
                input.attr('type', 'text');
                icon.removeClass('fa-eye far').addClass('fa-eye-slash fas');
            } else {
                input.attr('type', 'password');
                icon.removeClass('fa-eye-slash fas').addClass('fa-eye far');
            }
        });

        $('.btn-toggle-turn-pass').on('click', function() {
            var input = $('#omnipbx_turn_credential');
            var icon = $(this).find('i');
            if (input.attr('type') === 'password') {
                input.attr('type', 'text');
                icon.removeClass('fa-eye far').addClass('fa-eye-slash fas');
            } else {
                input.attr('type', 'password');
                icon.removeClass('fa-eye-slash fas').addClass('fa-eye far');
            }
        });

        // ==========================================
        // 5. Live WebSocket Connection Testers
        // ==========================================
        
        // Helper: Check if host is an IP
        function isIpAddress(host) {
            var clean = host.split(':')[0];
            return /^(\d{1,3}\.){3}\d{1,3}$/.test(clean);
        }

        // Test Voice WebSocket (/ws, subprotocol 'sip')
        $('#btn-test-voice-ws').on('click', function() {
            var wssUrl = ($('#preview-voice-wss').text() || '').trim();
            if (!wssUrl) {
                toastr.warning('Please enter an OmniPBX server host address first.');
                return;
            }

            $('#badge-voice-online, #badge-voice-offline').hide();
            $('#badge-voice-testing').css('display', 'inline-flex');

            var testSocket;
            var isHandled = false;
            var timeout = setTimeout(function() {
                if (!isHandled) {
                    isHandled = true;
                    if (testSocket) {
                        try { testSocket.close(); } catch(e) {}
                    }
                    $('#badge-voice-testing').hide();
                    $('#badge-voice-offline').css('display', 'inline-flex').text('Timed Out (5s)');
                    toastr.error('Voice WebSocket timed out. Ensure port 8444 is open in firewall.');
                }
            }, 5000);

            try {
                // Must specify subprotocol 'sip' for Asterisk WebRTC
                testSocket = new WebSocket(wssUrl, 'sip');
                
                testSocket.onopen = function() {
                    if (isHandled) return;
                    isHandled = true;
                    clearTimeout(timeout);
                    $('#badge-voice-testing').hide();
                    $('#badge-voice-online').css('display', 'inline-flex');
                    toastr.success('Voice WebSocket connected successfully via port 8444 (Subprotocol: sip)!');
                    setTimeout(function() {
                        try { testSocket.close(); } catch(e) {}
                    }, 500);
                };

                testSocket.onerror = function() {
                    if (isHandled) return;
                    isHandled = true;
                    clearTimeout(timeout);
                    $('#badge-voice-testing').hide();
                    $('#badge-voice-offline').css('display', 'inline-flex');
                    
                    var hostVal = $('#omnipbx_server_host').val();
                    if (isIpAddress(hostVal)) {
                        toastr.error('Failed to connect. Since this is an IP address, please click "Open OmniPBX & Accept SSL" to trust the certificate in this browser.');
                    } else {
                        toastr.error('Voice WebSocket connection failed. Check host port 8444 or SSL certificate.');
                    }
                };
            } catch (err) {
                isHandled = true;
                clearTimeout(timeout);
                $('#badge-voice-testing').hide();
                $('#badge-voice-offline').css('display', 'inline-flex');
                toastr.error('WebSocket Error: ' + err.message);
            }
        });

        // Test CRM Live Events WebSocket (/ws/crm)
        $('#btn-test-crm-ws').on('click', function() {
            var crmUrl = ($('#preview-crm-wss').text() || '').trim();
            var apiKey = ($('#omnipbx_webhook_key').val() || '').trim();

            if (!crmUrl) {
                toastr.warning('Please enter an OmniPBX server host address first.');
                return;
            }

            var finalUrl = crmUrl;
            if (apiKey) {
                finalUrl += (finalUrl.indexOf('?') === -1 ? '?' : '&') + 'api_key=' + encodeURIComponent(apiKey);
            }

            $('#badge-crm-online, #badge-crm-offline').hide();
            $('#badge-crm-testing').css('display', 'inline-flex');

            var crmSocket;
            var isHandled = false;
            var timeout = setTimeout(function() {
                if (!isHandled) {
                    isHandled = true;
                    if (crmSocket) {
                        try { crmSocket.close(); } catch(e) {}
                    }
                    $('#badge-crm-testing').hide();
                    $('#badge-crm-offline').css('display', 'inline-flex').text('Timed Out (5s)');
                    toastr.error('CRM Events stream timed out.');
                }
            }, 5000);

            try {
                crmSocket = new WebSocket(finalUrl);

                crmSocket.onopen = function() {
                    if (isHandled) return;
                    isHandled = true;
                    clearTimeout(timeout);
                    $('#badge-crm-testing').hide();
                    $('#badge-crm-online').css('display', 'inline-flex');
                    toastr.success('CRM events WebSocket authenticated. The CRM app must keep a persistent listener to receive and save call events.');
                    setTimeout(function() {
                        try { crmSocket.close(); } catch(e) {}
                    }, 500);
                };

                crmSocket.onclose = function(e) {
                    if (isHandled) return;
                    if (e.code === 4401) {
                        isHandled = true;
                        clearTimeout(timeout);
                        $('#badge-crm-testing').hide();
                        $('#badge-crm-offline').css('display', 'inline-flex').text('Auth Failed (4401)');
                        toastr.warning('CRM WebSocket rejected: Invalid or missing API Key. Please enter your OmniPBX API Key.');
                    }
                };

                crmSocket.onerror = function() {
                    if (isHandled) return;
                    isHandled = true;
                    clearTimeout(timeout);
                    $('#badge-crm-testing').hide();
                    $('#badge-crm-offline').css('display', 'inline-flex');
                    toastr.error('Failed to connect to CRM Events WebSocket. Verify SSL acceptance and API Key.');
                };

            } catch (err) {
                isHandled = true;
                clearTimeout(timeout);
                $('#badge-crm-testing').hide();
                $('#badge-crm-offline').css('display', 'inline-flex');
                toastr.error('CRM Stream Error: ' + err.message);
            }
        });

        // ==========================================
        // 6. One-Click Copy Utilities
        // ==========================================
        function copyTextToClipboard(text, successMsg) {
            if (navigator.clipboard && navigator.clipboard.writeText) {
                navigator.clipboard.writeText(text).then(function() {
                    toastr.success(successMsg);
                });
            } else {
                var tempInput = $('<input>');
                $('body').append(tempInput);
                tempInput.val(text).select();
                document.execCommand('copy');
                tempInput.remove();
                toastr.success(successMsg);
            }
        }

        $(document).on('click', '.btn-copy-endpoint', function() {
            var target = $(this).data('target');
            var url = $(target).text().trim();
            copyTextToClipboard(url, 'Copied to clipboard!');
        });

        $('#btn-copy-webhook-key').on('click', function() {
            var key = ($('#omnipbx_webhook_key').val() || '').trim();
            if (!key) {
                toastr.info('Secret key field is empty.');
                return;
            }
            copyTextToClipboard(key, 'OmniPBX API Key copied!');
        });

        // Order Request Live Prefix Preview
        $('#order_request_prefix').on('input', function() {
            var val = $(this).val().trim() || 'OR';
            $('#prefix-preview').text(val);
        });

        // ==========================================
        // 7. Agent Extensions & Quick Helpers
        // ==========================================

        // Auto-sync hidden sip_username with extension on typing
        $(document).on('input', '.user-ext-input', function() {
            var row = $(this).closest('.crm-user-row');
            var ext = $(this).val().trim();
            row.find('.user-sip-user-input').val(ext);
            row.find('.ext-sync-label').text(ext || 'Same as Ext');
        });

        // Preset chip click (e.g. 101, 102...)
        $(document).on('click', '.ext-chip', function() {
            var chosenExt = $(this).data('ext');
            var row = $(this).closest('.crm-user-row');
            row.find('.user-ext-input').val(chosenExt).trigger('input');
            toastr.info('Selected Extension ' + chosenExt);
        });

        // Auto-Fill Sequential Extensions (101, 102, 103...)
        $('#btn-autofill-common-exts').on('click', function() {
            var baseExt = 101;
            var assignedCount = 0;

            // Find used extensions already filled
            var usedExts = [];
            $('.crm-user-row').each(function() {
                var ext = $(this).find('.user-ext-input').val().trim();
                if (ext && !isNaN(parseInt(ext, 10))) {
                    usedExts.push(parseInt(ext, 10));
                }
            });

            $('.crm-user-row:visible').each(function() {
                var row = $(this);
                var currentExt = row.find('.user-ext-input').val().trim();
                if (!currentExt) {
                    while (usedExts.indexOf(baseExt) !== -1) {
                        baseExt++;
                    }
                    row.find('.user-ext-input').val(baseExt).trigger('input');
                    usedExts.push(baseExt);
                    assignedCount++;
                    baseExt++;
                }
            });

            if (assignedCount > 0) {
                toastr.success('Auto-assigned extensions to ' + assignedCount + ' unassigned user(s). Remember to click Save.');
            } else {
                toastr.info('All visible users already have an extension assigned.');
            }
        });

        // Filter User Rows
        var currentFilter = 'all';

        function filterUserRows() {
            var searchTerm = ($('#crm-user-search-input').val() || '').toLowerCase().trim();
            var visibleCount = 0;

            $('.crm-user-row').each(function() {
                var row = $(this);
                var isAssigned = row.find('.user-ext-input').val().trim() !== '';
                var isEnabled = row.find('.user-phone-enabled-input').is(':checked');
                var searchData = row.data('search') || '';

                var matchesFilter = true;
                if (currentFilter === 'assigned' && !isAssigned) matchesFilter = false;
                if (currentFilter === 'unassigned' && isAssigned) matchesFilter = false;
                if (currentFilter === 'enabled' && !isEnabled) matchesFilter = false;

                var matchesSearch = !searchTerm || searchData.indexOf(searchTerm) !== -1;

                if (matchesFilter && matchesSearch) {
                    row.show();
                    visibleCount++;
                } else {
                    row.hide();
                }
            });

            if (visibleCount === 0) {
                $('#crm-no-search-results').show();
            } else {
                $('#crm-no-search-results').hide();
            }
        }

        $('#crm-user-search-input').on('keyup input', function() {
            filterUserRows();
        });

        $('.crm-filter-pill').on('click', function() {
            $('.crm-filter-pill').removeClass('active');
            $(this).addClass('active');
            currentFilter = $(this).data('filter');
            filterUserRows();
        });

        // Bulk Toggle All Phone Access
        $('#btn-toggle-all-phones').on('click', function() {
            var checkboxes = $('.crm-user-row:visible .user-phone-enabled-input');
            var anyUnchecked = checkboxes.filter(':not(:checked)').length > 0;
            checkboxes.prop('checked', anyUnchecked);
            toastr.info(anyUnchecked ? 'Enabled Webphone for visible users.' : 'Disabled Webphone for visible users.');
        });

        // ==========================================
        // 8. Single User Extension AJAX Save
        // ==========================================
        $(document).on('click', '.btn-save-user-ext', function() {
            var btn = $(this);
            var userId = btn.data('user-id');
            var row = $('#user-ext-row-' + userId);

            var extension = row.find('.user-ext-input').val().trim();
            var sipUsername = extension; // In OmniPBX, SIP username is always identical to extension
            var sipPassword = row.find('.user-sip-pass-input').val();
            var phoneEnabled = row.find('.user-phone-enabled-input').is(':checked') ? 1 : 0;

            btn.prop('disabled', true).html('<i class="fas fa-spinner fa-spin"></i>');

            $.ajax({
                url: "{{ route('crm.webphone.update_user_extension') }}",
                type: 'POST',
                data: {
                    _token: "{{ csrf_token() }}",
                    user_id: userId,
                    pbx_extension: extension,
                    pbx_sip_username: sipUsername,
                    pbx_sip_password: sipPassword,
                    pbx_phone_enabled: phoneEnabled
                },
                success: function(res) {
                    if (res.success) {
                        row.data('assigned', extension !== '');
                        row.data('enabled', phoneEnabled === 1);
                        row.attr('data-search', (row.data('search') + ' ' + extension).toLowerCase());

                        btn.css({'background': '#10b981', 'color': '#ffffff', 'border-color': '#10b981'})
                           .html('<i class="fas fa-check"></i> Saved');

                        setTimeout(function() {
                            btn.css({'background': '', 'color': '', 'border-color': ''})
                               .html('<i class="fas fa-check"></i> Save')
                               .prop('disabled', false);
                        }, 2000);

                        toastr.success(res.message || 'Extension saved successfully.');
                    } else {
                        btn.html('<i class="fas fa-check"></i> Save').prop('disabled', false);
                        toastr.error(res.message || 'Failed to save extension.');
                    }
                },
                error: function(xhr) {
                    btn.html('<i class="fas fa-check"></i> Save').prop('disabled', false);
                    var msg = xhr.responseJSON && xhr.responseJSON.message ? xhr.responseJSON.message : 'Error updating extension.';
                    toastr.error(msg);
                }
            });
        });
    });
</script>
@endsection
