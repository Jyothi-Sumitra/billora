export interface Product {
  id: number;
  name: string;
  description?: string | null;
  hsn_code?: string | null;
  product_type?: string | null;
  unit: string;
  default_rate: number;
  gst_rate: number;
  active: boolean;
}

export interface Customer {
  id: number;
  company_name: string;
  billing_address: string;
  gstin?: string | null;
  state: string;
  state_code: string;
  area?: string | null;
  phone?: string | null;
  email?: string | null;
  active: boolean;
  deactivated_at?: string | null;
}

export interface FinancialYearOption {
  short: string;
  label: string;
  start_date: string;
  end_date: string;
  is_current: boolean;
}

export interface VoucherSeries {
  id: number;
  series_kind: 'INVOICE' | 'BR' | 'CR' | 'ADV' | 'ADJ';
  prefix: string;
  financial_year: string;
  starting_number: number;
  next_number: number;
  padding: number;
  active: boolean;
}

export interface LedgerTransaction {
  id: number;
  transaction_date: string;
  financial_year: string;
  entry_type: string;
  voucher_type: string;
  voucher_number: string;
  particulars: string;
  first_item_qty?: string | null;
  extra_items?: { description: string; quantity: string; unit: string }[];
  debit_amount: string;
  credit_amount: string;
  running_balance: string;
  running_balance_display: string;
  source_type: string;
  source_id: number;
  invoice_id?: number | null;
  payment_receipt_id?: number | null;
  allocations?: {
    invoice_id: number;
    invoice_number: string;
    voucher_type: string;
    allocated_amount: string;
  }[];
  allocation_label?: string | null;
  payment_mode?: string | null;
  payment_status?: string | null;
}

export interface CustomerLedgerResponse {
  customer: Customer;
  period: {
    from_date: string | null;
    to_date: string | null;
    financial_year: string | null;
  };
  summary: {
    opening_balance: string;
    opening_balance_display: string;
    total_debit: string;
    total_credit: string;
    closing_balance: string;
    closing_balance_display: string;
    outstanding_amount: string;
    outstanding_amount_display: string;
  };
  voucher_types: string[];
  pagination: {
    page: number;
    page_size: number;
    total_items: number;
    total_pages: number;
  };
  transactions: LedgerTransaction[];
}

export interface OutstandingInvoice {
  id: number;
  number: string;
  issue_date: string;
  financial_year: string | null;
  voucher_type: string;
  grand_total: string;
  paid_amount: string;
  remaining_balance: string;
}

export interface PaymentReceipt {
  id: number;
  customer_id: number;
  customer_name?: string;
  receipt_date: string;
  financial_year: string;
  amount: string;
  payment_mode: 'CASH' | 'BANK_TRANSFER' | 'UPI' | 'CHEQUE' | 'OTHER';
  account_name: string;
  transaction_reference?: string | null;
  narration?: string | null;
  voucher_type: string;
  voucher_number: string;
  settlement_status: string;
  allocated_amount: string;
  excess_advance_amount: string;
  status: 'RECORDED' | 'REVERSED';
  reversal_reason?: string | null;
  allocations?: { invoice_id: number; invoice_number?: string | null; allocated_amount: string }[];
}
