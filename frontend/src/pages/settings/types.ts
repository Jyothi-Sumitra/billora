export interface BackupSnapshotMeta {
  id: number;
  label: string;
  checksum_sha256: string;
  encrypted: boolean;
  size_bytes: number;
  record_counts: Record<string, number>;
  created_at: string | null;
}

export interface SettingsBundle {
  support_email?: string;
  user: {
    id: number;
    full_name: string;
    email: string;
    role: 'DEVELOPER' | 'ADMIN' | 'ACCOUNTANT';
    auth_provider?: string;
    email_verified?: boolean;
  };
  summary: {
    user_count: number;
    audit_count: number;
    template_mode: string;
    template_filename: string | null;
    has_logo: boolean;
    has_signature: boolean;
  };
  profile: {
    name: string;
    gstin: string;
    registration_details: string;
    business_type: string;
    address: string;
    city: string;
    state: string;
    state_code: string;
    pincode: string;
    phone: string;
    email: string;
    website: string;
    bank_name: string;
    account_number: string;
    account_holder_name: string;
    ifsc_code: string;
    branch: string;
    terms: string;
    has_logo: boolean;
    has_signature: boolean;
  };
  invoice: {
    invoice_type: string;
    invoice_prefix: string;
    voucher_prefix: string;
    next_invoice_number: number;
    voucher_padding: number;
    manual_numbering: boolean;
    fy_numbering: boolean;
    default_notes: string;
    default_payment_terms: string;
    default_due_days: number;
    invoice_footer: string;
    terms: string;
    pdf_page_size: string;
    pdf_filename_format: string;
    invoice_layout: string;
    show_dc_fields: boolean;
    show_transport_fields: boolean;
    show_bank_details: boolean;
    show_signature: boolean;
  };
  tax: {
    gstin: string;
    gst_registration_type: string;
    default_gst_rate: number;
    default_hsn_code: string;
    default_place_of_supply: string;
    tax_inclusive_pricing: boolean;
    reverse_charge_applicable: boolean;
    rounding_mode: string;
    gst_invoice_format: string;
  };
  payment: {
    bank_name: string;
    account_number: string;
    account_holder_name: string;
    ifsc_code: string;
    branch: string;
    cash_account_name: string;
    upi_id: string;
    upi_name: string;
    cheque_favouring: string;
    supported_payment_modes: string;
    default_payment_mode: string;
    payment_receipt_format: string;
    require_payment_reference: boolean;
    payment_narration_template: string;
    allow_customer_advance: boolean;
    auto_allocate_fifo: boolean;
  };
  financial_year: {
    active_financial_year: string;
    fy_start_month: number;
    fy_start_day: number;
    currency: string;
    date_format: string;
    number_format: string;
    decimal_precision: number;
    locked_until_date: string | null;
    closed_financial_years: string[];
  };
  notifications: {
    notify_invoice_created: boolean;
    notify_payment_received: boolean;
    notify_overdue_invoices: boolean;
    overdue_alert_days: number;
    notify_outstanding_balance: boolean;
    notify_payment_reminders: boolean;
    notify_backup_completion: boolean;
    notify_security_alerts: boolean;
    email_provider: string;
    email_sender: string;
    email_enabled: boolean;
    whatsapp_provider: string;
    whatsapp_number: string;
    whatsapp_enabled: boolean;
  };
  appearance: {
    theme_mode: 'light' | 'dark';
    accent_color: string;
    sidebar_collapsed: boolean;
    language: string;
    currency_display: string;
    date_format: string;
    number_format: string;
    default_dashboard_period: string;
    table_density: 'comfortable' | 'compact';
    default_landing_page: string;
    invoice_preview_zoom: number;
  };
  security: {
    session_timeout_minutes: number;
    two_factor_ready: boolean;
    recovery_email: string;
  };
  data: {
    auto_backup_enabled: boolean;
    last_backup_at: string | null;
    backups?: BackupSnapshotMeta[];
  };
}
