export interface ApiResponse<T = any> {
  success: boolean;
  message: string;
  data: T;
  errors: any;
  /** Machine-readable error code, e.g. AUTH_REQUIRED, SESSION_EXPIRED, FORBIDDEN */
  code?: string;
  meta?: {
    total?: number;
    page?: number;
    limit?: number;
    page_size?: number;
    /** POST /garment-styles: true when an existing style was returned. */
    reused?: boolean;
  };
}

export interface Customer {
  id: number;
  code: string;
  company_name: string;
  contact_person?: string | null;
  email?: string | null;
  phone?: string | null;
  billing_address: string;
  tax_number?: string | null;
  payment_terms_days: number;
  credit_limit: string; // Decimal returned as string
  is_active: boolean;
  created_at?: string;
  updated_at?: string;
  styles?: GarmentStyle[];
  rate_cards?: CustomerProcessRate[];
}

/** Editable customer details (code and status excluded). */
export interface CustomerUpdatePayload {
  company_name?: string;
  contact_person?: string | null;
  email?: string | null;
  phone?: string | null;
  billing_address?: string;
  tax_number?: string | null;
  payment_terms_days?: number;
  credit_limit?: string;
}

export interface CustomerCreatePayload extends CustomerUpdatePayload {
  code: string;
  company_name: string;
  billing_address: string;
}

export interface GarmentStyle {
  id: number;
  customer_id: number;
  /** Customer's own style number, stored exactly as entered (never generated). */
  style_code: string;
  style_name?: string | null;
  style_description?: string | null;
  garment_type?: string | null;
  fabric_spec?: string | null;
  standard_unit_weight_kg: string; // Decimal returned as string
  is_active: boolean;
  customer_code?: string | null;
  customer_name?: string | null;
  /** True once used on a GRN (the style number is then locked). */
  in_use?: boolean;
  created_at?: string;
  updated_at?: string;
}

export interface StylePayload {
  customer_id?: number;
  style_code?: string;
  style_name?: string | null;
  style_description?: string | null;
  garment_type?: string | null;
  fabric_spec?: string | null;
  standard_unit_weight_kg?: string;
}

export interface StyleListFilters {
  customer_id?: number | '';
  q?: string;
  status?: 'all' | 'active' | 'inactive';
  page?: number;
  page_size?: number;
}

export interface CustomerLookup {
  id: number;
  code: string;
  company_name: string;
  is_active: boolean;
}

// ---------------------------------------------------------------------------
// Goods Received Notes
// ---------------------------------------------------------------------------

export type GrnStatus = 'DRAFT' | 'CONFIRMED' | 'CANCELLED';

export interface UserBrief {
  id: number;
  username: string | null;
  full_name: string | null;
}

export interface GrnItem {
  id: number;
  grn_id: number;
  style_id: number;
  style_code: string | null;
  style_name: string | null;
  style_is_active: boolean | null;
  received_qty: number;
  remarks: string | null;
}

export interface GrnSummary {
  id: number;
  /** System-generated number (internal / secondary reference). */
  grn_number: string;
  /** Preprinted number from the physical GRN book (primary user-facing reference).
   *  null only for legacy GRNs recorded before paper numbers were captured. */
  paper_grn_number: string | null;
  customer_id: number;
  customer_code: string;
  customer_name: string;
  received_date: string;
  customer_reference: string | null;
  vehicle_number: string | null;
  status: GrnStatus;
  /** Optimistic-lock version: send it back with every change. */
  version: number;
  item_count: number;
  total_qty: number;
  created_at: string | null;
  confirmed_at: string | null;
  cancelled_at: string | null;
}

export interface Grn extends GrnSummary {
  remarks: string | null;
  cancel_reason: string | null;
  created_by: UserBrief | null;
  confirmed_by: UserBrief | null;
  cancelled_by: UserBrief | null;
  customer_is_active: boolean;
  updated_at: string | null;
  items: GrnItem[];
}

export interface GrnItemPayload {
  id?: number;
  style_id: number;
  received_qty: number;
  remarks?: string | null;
}

export interface GrnPayload {
  paper_grn_number?: string;
  customer_id: number;
  received_date: string;
  customer_reference?: string | null;
  vehicle_number?: string | null;
  remarks?: string | null;
  items: GrnItemPayload[];
  version?: number;
}

export interface GrnListFilters {
  customer_id?: number | '';
  status?: GrnStatus | '';
  date_from?: string;
  date_to?: string;
  q?: string;
  page?: number;
  page_size?: number;
}

export interface CustomerProcessRate {
  id: number;
  customer_id: number;
  process_definition_id: number;
  process_name?: string | null;
  garment_style_id?: number | null;
  style_code?: string | null;
  unit_rate_per_piece: string; // Decimal returned as string
  effective_from: string;
  effective_to?: string | null;
  is_active: boolean;
}

export interface Vendor {
  id: number;
  code: string;
  company_name: string;
  contact_person?: string | null;
  email?: string | null;
  phone?: string | null;
  address: string;
  tax_number?: string | null;
  payment_terms_days: number;
  is_active: boolean;
  created_at?: string;
  updated_at?: string;
}

export interface ChemicalItem {
  id: number;
  code: string;
  name: string;
  category: string;
  uom: string;
  hazard_class?: string | null;
  reorder_level: string; // Decimal returned as string
  current_stock_total: string; // Decimal returned as string
  moving_avg_unit_cost: string; // Decimal returned as string
  is_active: boolean;
  created_at?: string;
  updated_at?: string;
}

export interface ProcessDefinition {
  id: number;
  code: string;
  name: string;
  category: string;
  standard_duration_minutes: number;
  standard_liquor_ratio: string;
  standard_temp_celsius?: string | null; // Decimal returned as string
  is_active: boolean;
}

export interface Machine {
  id: number;
  code: string;
  name: string;
  machine_type: string;
  max_capacity_kg: string; // Decimal returned as string
  water_flow_rate_lpm: string; // Decimal returned as string
  is_operational: boolean;
}

// ---------------------------------------------------------------------------
// Authentication
// ---------------------------------------------------------------------------

export type Permission =
  | 'customers:read' | 'customers:write'
  | 'vendors:read' | 'vendors:write'
  | 'chemicals:read' | 'chemicals:write'
  | 'processes:read' | 'processes:write'
  | 'machines:read' | 'machines:write'
  | 'styles:read' | 'styles:write'
  | 'grns:read' | 'grns:write' | 'grns:confirm'
  | 'production_lots:read' | 'production_lots:write'
  | 'users:manage';

export interface AuthUser {
  id: number;
  username: string;
  email: string;
  full_name: string;
  is_active: boolean;
  /** True while the account holds an administrator-issued temporary password. */
  must_change_password: boolean;
  roles: string[];
}

export interface AuthSession {
  user: AuthUser;
  /** Decided by the backend; the UI only uses this to hide actions. */
  permissions: Permission[];
  session_expires_at: string | null;
  csrf_token?: string;
}

// ---------------------------------------------------------------------------
// Administrator user management
// ---------------------------------------------------------------------------

export const ROLE_NAMES = [
  'ADMIN',
  'PRODUCTION_MANAGER',
  'FLOOR_OPERATOR',
  'QUALITY_INSPECTOR',
  'STOREKEEPER',
  'MERCHANDISER',
  'FINANCE_OFFICER',
] as const;

export type RoleName = (typeof ROLE_NAMES)[number];

export interface ManagedUser extends AuthUser {
  is_self: boolean;
  is_last_active_admin: boolean;
  created_at: string | null;
  updated_at: string | null;
}

export interface CreateUserPayload {
  username: string;
  full_name: string;
  email: string;
  password: string;
  roles: RoleName[];
  is_active: boolean;
}

export type UpdateUserPayload = Partial<Pick<ManagedUser, 'username' | 'full_name' | 'email'>>;

export interface UserListFilters {
  q?: string;
  role?: RoleName | '';
  status?: 'all' | 'active' | 'inactive';
}

// ---------------------------------------------------------------------------
// Production Lots (Step 9.3.1)
// ---------------------------------------------------------------------------

export type ProductionLotStatus = 'DRAFT' | 'CANCELLED';
/** Derived summary of a GRN item, not a lot lifecycle status. */
export type AllocationStatus = 'UNALLOCATED' | 'PARTIALLY_ALLOCATED' | 'FULLY_ALLOCATED';

/** Source GRN item fields shared by available items and lots. */
export interface LotSource {
  grn_item_id: number;
  grn_id: number;
  grn_number: string;
  paper_grn_number: string | null;
  received_date: string | null;
  customer_id: number;
  customer_code: string;
  customer_name: string;
  customer_is_active: boolean;
  style_id: number;
  style_code: string;
  style_name: string | null;
  style_is_active: boolean;
  received_qty: number;
}

export interface AvailableGrnItem extends LotSource {
  allocated_qty: number;
  available_qty: number;
  allocation_status: AllocationStatus;
  lot_count: number;
}

export interface ProductionLotSummary extends LotSource {
  id: number;
  lot_number: string;
  lot_name: string | null;
  planned_qty: number;
  status: ProductionLotStatus;
  version: number;
  created_at: string | null;
  updated_at: string | null;
  cancelled_at: string | null;
}

export interface LotAllocationContext {
  received_qty: number;
  allocated_qty: number;
  available_qty: number;
  allocation_status: AllocationStatus;
  draft_lot_count: number;
  /** Largest planned quantity this (draft) lot could be given right now. */
  max_planned_qty: number | null;
}

export interface ProductionLot extends ProductionLotSummary {
  customer_instructions: string | null;
  remarks: string | null;
  cancel_reason: string | null;
  created_by: UserBrief | null;
  updated_by: UserBrief | null;
  cancelled_by: UserBrief | null;
  allocation: LotAllocationContext;
}

export interface ProductionLotTotals {
  confirmed_received_qty: number;
  allocated_qty: number;
  unallocated_qty: number;
  draft_lot_count: number;
  cancelled_lot_count: number;
  confirmed_item_count: number;
  fully_allocated_item_count: number;
  partially_allocated_item_count: number;
  unallocated_item_count: number;
}

export interface LotCreatePayload {
  grn_item_id: number;
  planned_qty: number;
  lot_name?: string | null;
  customer_instructions?: string | null;
  remarks?: string | null;
}

/** Partial update: only fields present change; `version` is required. */
export interface LotUpdatePayload {
  version: number;
  planned_qty?: number;
  lot_name?: string | null;
  customer_instructions?: string | null;
  remarks?: string | null;
}

export type AllocationFilter = 'open' | 'unallocated' | 'partial' | 'full' | 'all';
export type LotSort = 'newest' | 'oldest' | 'lot_number' | 'qty_desc' | 'qty_asc';
