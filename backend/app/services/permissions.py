from sqlalchemy.orm import Session
from app.models import BusinessMembership, MembershipRole, Permission, RolePermission

V1_PERMISSIONS: list[tuple[str, str, str]] = [
    ("dashboard.read", "overview", "View Business / Accounting Overview dashboard"),
    ("invoices.read", "invoices", "View invoices, invoice history, and download invoice PDFs"),
    ("invoices.create", "invoices", "Create invoice drafts and issue invoices"),
    ("invoices.cancel", "invoices", "Cancel issued invoices"),
    ("customers.read", "customers", "View customers and areas"),
    ("customers.create", "customers", "Create new customer accounts"),
    ("customers.update", "customers", "Update customer details"),
    ("customers.delete", "customers", "Delete or deactivate/reactivate customers"),
    ("products.read", "products", "View and select products and services"),
    ("products.manage", "products", "Create and edit product masters and tax rates"),
    ("ledger.read", "ledger", "View customer party ledger, statements, and balances"),
    ("opening_balance.manage", "ledger", "Record customer opening balances"),
    ("adjustments.manage", "ledger", "Post manual financial ledger adjustments"),
    ("payments.read", "payments", "View payment receipts, vouchers, and classification preview"),
    ("payments.record", "payments", "Record verified customer payments"),
    ("payments.reverse", "payments", "Edit or reverse recorded payment receipts"),
    ("reports.read", "reports", "View outstanding balances and financial reports"),
    ("settings.manage", "settings", "Configure business profile, invoice/GST/bank settings, and backups"),
    ("team.manage", "team", "Invite, revoke, deactivate, and manage business accountants"),
    ("audit_logs.read", "audit", "View business audit logs"),
]

FIXED_ACCOUNTANT_PERMISSIONS_V1: frozenset[str] = frozenset(
    {
        "dashboard.read",
        "invoices.read",
        "invoices.create",
        "customers.read",
        "customers.create",
        "customers.update",
        "products.read",
        "ledger.read",
        "payments.read",
        "payments.record",
        "reports.read",
    }
)

ALL_BUSINESS_PERMISSIONS_V1: frozenset[str] = frozenset(p[0] for p in V1_PERMISSIONS)

V1_ROLE_PERMISSIONS: dict[MembershipRole, frozenset[str]] = {
    MembershipRole.ADMIN: ALL_BUSINESS_PERMISSIONS_V1,
    MembershipRole.ACCOUNTANT: FIXED_ACCOUNTANT_PERMISSIONS_V1,
}


def resolve_permissions(membership: BusinessMembership) -> frozenset[str]:
    """Central V1 permission evaluator.

    In V1, all Accountants share the fixed permission profile regardless of
    custom overrides. Future V2 releases can merge `custom_permissions_json`
    here without rewriting authentication or route guards.
    """
    return V1_ROLE_PERMISSIONS.get(membership.role, frozenset())


def has_permission(membership: BusinessMembership, permission_key: str) -> bool:
    return permission_key in resolve_permissions(membership)


def seed_permissions(db: Session) -> None:
    existing_perms = {p.key for p in db.query(Permission).all()}
    for key, category, description in V1_PERMISSIONS:
        if key not in existing_perms:
            db.add(Permission(key=key, category=category, description=description))
    db.flush()

    existing_rp = {(rp.role, rp.permission_key) for rp in db.query(RolePermission).all()}
    for role, keys in V1_ROLE_PERMISSIONS.items():
        for key in keys:
            if (role, key) not in existing_rp:
                db.add(RolePermission(role=role, permission_key=key))
    db.flush()
