from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

PAISE = Decimal("0.01")
def money(value: Decimal) -> Decimal: return value.quantize(PAISE, rounding=ROUND_HALF_UP)
@dataclass(frozen=True)
class TaxLine:
    taxable: Decimal; cgst: Decimal; sgst: Decimal; igst: Decimal
def calculate_line(quantity: Decimal, rate: Decimal, gst_rate: Decimal, intra_state: bool) -> TaxLine:
    taxable = money(quantity * rate); tax = money(taxable * gst_rate / Decimal("100"))
    return TaxLine(taxable, money(tax / 2) if intra_state else Decimal("0.00"), money(tax / 2) if intra_state else Decimal("0.00"), Decimal("0.00") if intra_state else tax)
ONES=["Zero","One","Two","Three","Four","Five","Six","Seven","Eight","Nine","Ten","Eleven","Twelve","Thirteen","Fourteen","Fifteen","Sixteen","Seventeen","Eighteen","Nineteen"]
TENS=["","","Twenty","Thirty","Forty","Fifty","Sixty","Seventy","Eighty","Ninety"]
def _under_thousand(n:int)->str:
    if n<20:return ONES[n]
    if n<100:return TENS[n//10]+(" "+ONES[n%10] if n%10 else "")
    return ONES[n//100]+" Hundred"+(" "+_under_thousand(n%100) if n%100 else "")
def amount_in_words(value: Decimal) -> str:
    value=money(value); n=int(value); p=int((value-n)*100)
    if n==0: words="Zero"
    else:
        parts=[]
        for divisor,label in ((10000000,"Crore"),(100000,"Lakh"),(1000,"Thousand")):
            if n>=divisor: parts.extend([_under_thousand(n//divisor),label]); n%=divisor
        if n: parts.append(_under_thousand(n))
        words=" ".join(parts)
    return f"Rupees {words}"+(f" and {p:02d} Paise" if p else " Only")
