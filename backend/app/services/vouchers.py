from datetime import date
from fastapi import HTTPException
from sqlalchemy.orm import Session
from app.models import Business, BusinessSettings, VoucherSeries, VoucherSeriesKind
from app.services.financial_year import date_to_fy_short, normalize_fy


def format_seq(seq: int, padding: int) -> str:
    return str(seq).zfill(padding) if padding > 0 else str(seq)


def get_or_create_voucher_series(
    db: Session,
    business_id: int,
    kind: VoucherSeriesKind,
    prefix: str,
    financial_year: str = "ALL",
    starting_number: int = 1,
    padding: int = 0,
    lock: bool = True,
) -> VoucherSeries:
    fy = normalize_fy(financial_year) if financial_year != "ALL" else "ALL"
    q = db.query(VoucherSeries).filter_by(
        business_id=business_id,
        series_kind=kind,
        prefix=prefix,
        financial_year=fy,
    )
    if lock:
        q = q.with_for_update()
    series = q.first()
    if not series:
        series = VoucherSeries(
            business_id=business_id,
            series_kind=kind,
            prefix=prefix,
            financial_year=fy,
            starting_number=starting_number,
            next_number=starting_number,
            padding=padding,
            active=True,
        )
        db.add(series)
        db.flush()
    return series


def configure_voucher_series(
    db: Session,
    business: Business,
    series_kind: VoucherSeriesKind,
    prefix: str,
    financial_year: str,
    starting_number: int,
    padding: int = 0,
    active: bool = True,
) -> VoucherSeries:
    prefix_clean = prefix.strip().upper()
    if not prefix_clean:
        raise HTTPException(422, "Voucher prefix is required")
    if starting_number < 1:
        raise HTTPException(422, "Starting number must be at least 1")
    if padding < 0 or padding > 10:
        raise HTTPException(422, "Numbering padding must be between 0 and 10")

    fy = "ALL" if financial_year.upper() == "ALL" else normalize_fy(financial_year)
    if series_kind == VoucherSeriesKind.INVOICE and fy == "ALL":
        raise HTTPException(422, "Invoice voucher series requires a financial year (e.g. 26-27)")

    if active and series_kind == VoucherSeriesKind.INVOICE:
        # Deactivate other active INVOICE series in the same financial year so one active series is used
        db.query(VoucherSeries).filter(
            VoucherSeries.business_id == business.id,
            VoucherSeries.series_kind == VoucherSeriesKind.INVOICE,
            VoucherSeries.financial_year == fy,
            VoucherSeries.prefix != prefix_clean,
        ).update({"active": False})

    series = (
        db.query(VoucherSeries)
        .filter_by(
            business_id=business.id,
            series_kind=series_kind,
            prefix=prefix_clean,
            financial_year=fy,
        )
        .with_for_update()
        .first()
    )
    if series:
        if starting_number > series.next_number:
            series.next_number = starting_number
        series.starting_number = starting_number
        series.padding = padding
        series.active = active
    else:
        series = VoucherSeries(
            business_id=business.id,
            series_kind=series_kind,
            prefix=prefix_clean,
            financial_year=fy,
            starting_number=starting_number,
            next_number=starting_number,
            padding=padding,
            active=active,
        )
        db.add(series)

    if series_kind == VoucherSeriesKind.INVOICE and active:
        settings = db.query(BusinessSettings).filter_by(business_id=business.id).with_for_update().one()
        settings.voucher_prefix = prefix_clean
        settings.active_financial_year = fy
        settings.voucher_padding = padding
        settings.next_invoice_number = series.next_number

    db.commit()
    db.refresh(series)
    return series


def allocate_invoice_voucher(
    db: Session,
    business: Business,
    issue_date: date,
) -> tuple[str, str, str, str]:
    """Allocate the next invoice number under the business's configured voucher series for issue_date's FY.

    Returns (full_number, financial_year, voucher_type, voucher_number), e.g. ('GST/26-27/505', '26-27', 'GST/26-27', '505').
    """
    settings = db.query(BusinessSettings).filter_by(business_id=business.id).with_for_update().one()
    fy = date_to_fy_short(issue_date)

    series = (
        db.query(VoucherSeries)
        .filter_by(
            business_id=business.id,
            series_kind=VoucherSeriesKind.INVOICE,
            financial_year=fy,
            active=True,
        )
        .with_for_update()
        .order_by(VoucherSeries.id.desc())
        .first()
    )
    if not series:
        prefix = (settings.voucher_prefix or settings.invoice_prefix or "GST").strip().upper()
        start_num = settings.next_invoice_number if fy == settings.active_financial_year else 1
        series = get_or_create_voucher_series(
            db,
            business.id,
            VoucherSeriesKind.INVOICE,
            prefix,
            financial_year=fy,
            starting_number=start_num,
            padding=settings.voucher_padding,
            lock=True,
        )

    seq = series.next_number
    series.next_number += 1
    if fy == settings.active_financial_year:
        settings.next_invoice_number = series.next_number

    voucher_type = f"{series.prefix}/{fy}"
    voucher_number = format_seq(seq, series.padding)
    full_number = f"{voucher_type}/{voucher_number}"
    return full_number, fy, voucher_type, voucher_number


def get_active_invoice_voucher_type(db: Session, business_id: int, ref_date: date) -> str:
    fy = date_to_fy_short(ref_date)
    series = (
        db.query(VoucherSeries)
        .filter_by(
            business_id=business_id,
            series_kind=VoucherSeriesKind.INVOICE,
            financial_year=fy,
            active=True,
        )
        .first()
    )
    if series:
        return f"{series.prefix}/{fy}"
    settings = db.query(BusinessSettings).filter_by(business_id=business_id).first()
    prefix = (settings.voucher_prefix if settings and settings.voucher_prefix else "GST").strip().upper()
    return f"{prefix}/{fy}"


def allocate_series_number(
    db: Session,
    business_id: int,
    kind: VoucherSeriesKind,
    prefix: str,
    financial_year: str,
) -> tuple[str, str]:
    """Allocate next sequential number for BR, CR, ADV, or ADJ series."""
    fy = normalize_fy(financial_year)
    series = (
        db.query(VoucherSeries)
        .filter_by(business_id=business_id, series_kind=kind, financial_year=fy, active=True)
        .with_for_update()
        .first()
    )
    if not series:
        series = get_or_create_voucher_series(
            db,
            business_id,
            kind,
            prefix=prefix,
            financial_year="ALL",
            starting_number=1,
            padding=0,
            lock=True,
        )
    seq = series.next_number
    series.next_number += 1
    return series.prefix, format_seq(seq, series.padding)
