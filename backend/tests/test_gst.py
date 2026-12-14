from decimal import Decimal
from app.services.gst import amount_in_words, calculate_line
def test_intra_state_splits_gst_and_rounds():
    tax=calculate_line(Decimal("3"),Decimal("333.33"),Decimal("18"),True)
    assert tax.taxable==Decimal("999.99")
    assert tax.cgst==Decimal("90.00") and tax.sgst==Decimal("90.00") and tax.igst==0
def test_inter_state_uses_igst():
    tax=calculate_line(Decimal("2"),Decimal("100"),Decimal("5"),False)
    assert tax.igst==Decimal("10.00") and tax.cgst==0 and tax.sgst==0
def test_indian_amount_words():
    assert amount_in_words(Decimal("1234567.50"))=="Rupees Twelve Lakh Thirty Four Thousand Five Hundred Sixty Seven and 50 Paise"
