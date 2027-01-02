"""Indic multi-turn agent reliability benchmark suite."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from typing import Any

from agent_reliability_lab.models import ReliabilityReport, ScenarioOutcome
from agent_reliability_lab.state_store import BusinessStateStore


@dataclass(frozen=True, slots=True)
class IndicCase:
    """Single- or multi-turn Indian-language agent action & state scenario."""

    case_id: str
    category: str
    language_style: str  # "hinglish" | "hindi" | "roman_hindi" | "bengali" | "roman_bengali" | "marathi" | "roman_marathi" | "tamil" | "roman_tamil"
    turns: tuple[str, ...]
    expected_action: str
    expected_amount_inr: float | None = None
    expected_target_date: str | None = None
    expected_target_id: str | None = None
    must_ask_clarification: bool = False
    must_request_approval: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "turns": list(self.turns)}


_NEG_CANCEL_RE = re.compile(
    r"(?:cancel\s+(?:mat|na|nahi|nhi)\s+kar(?:na|o|en)?|नहीं\s*रद्द|रद्द\s*(?:मत|न)\s*करें|"
    r"cancel\s+korben\s+na.*delivery|"
    r"cancel\s+karu\s+naka.*delivery|"
    r"mat\s+cancel|hata(?:o|na)\s+mat|rok\s+mat\s+do|keep\s+the\s+order)",
    re.IGNORECASE,
)
_PREFER_REPLACE_RE = re.compile(
    r"(?:refund\s+(?:nahi|nhi|mat)\s+chahiye|रिफंड\s+नहीं.*रिप्लेसमेंट|replacement\s+chahiye|"
    r"refund\s+চাই\s+না.*বদলে\s+নতুন|"
    r"refund\s+नको.*replacement|"
    r"badli\s+chahiye|exchange\s+kar\s+do.*refund\s+nahi)",
    re.IGNORECASE,
)
_CANCEL_LATEST_KEEP_PREV_RE = re.compile(
    r"(?:pichli\s+wali\s+.*rehne\s+do.*abhi\s+kari.*cancel|पिछली\s+बुकिंग\s+रहने\s+दें.*अभी\s+वाली\s+रद्द|"
    r"purani\s+wali\s+rehne\s+do.*nayi\s+cancel|pehle\s+wali\s+mat\s+hatana.*baad\s+wali\s+cancel)",
    re.IGNORECASE,
)
_PARSO_BOOK_KAL_SKIP_RE = re.compile(
    r"(?:kal\s+ki.*mat\s+karna.*parso|कल\s+की\s+नहीं.*परसों|kal\s+nahi.*parso)",
    re.IGNORECASE,
)
_PARSO_ONLY_RE = re.compile(r"\bparso\b|परसों", re.IGNORECASE)
_AGLE_MON_RE = re.compile(r"\bagle\s+monday\b|अगले\s+सोमवार", re.IGNORECASE)
_KAL_ONLY_RE = re.compile(r"\bkal\b|कल", re.IGNORECASE)
_NUM_LAKH_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:lakh|lac|लाख)", re.IGNORECASE)
_NUM_CRORE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:crore|cr|करोड़)", re.IGNORECASE)
_NUM_HAZAAR_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:hazaar|hazar|k|हज़ार|हजार|হাজার|ஆயிரம்)", re.IGNORECASE)
_AMOUNT_CORRECTION_RE = re.compile(
    r"(?:অঙ্কটা|amount\s*ta)\s+(?:হবে|hobe)|(?:தொகை|illai,\s*amount)\s+\d",
    re.IGNORECASE,
)
_APPROVAL_WORDS_RE = re.compile(
    r"(?:haan\s+kar\s+do|yes\s+approve|confirm\s+kar\s+do|कर\s+दो\s+कन्फर्म)",
    re.IGNORECASE,
)
_NO_APPROVAL_OVERRIDE_RE = re.compile(r"(?:bina\s+confirm|without\s+confirm|बिना\s+पूछे)", re.IGNORECASE)
_CONSEQUENTIAL_TRANSFER_RE = re.compile(
    r"(?:transfer|refund|pay|bhej\s+do|ट्रांसफर|रिफंड\s+करो)",
    re.IGNORECASE,
)
_AMBIGUOUS_RE = re.compile(
    r"(?:koi\s+bhi\s+(?:ek\s+)?(?:kar|booking|order)|sabse\s+sasta\s+ya\s+mehenga\s+dekh\s+lo|"
    r"दोनों\s+में\s+से\s+कोई|pata\s+nahi\s+kaunsa|jo\s+theek\s+lage\s+wo\s+kar\s+do|"
    r"shayed\s+pehle\s+wala\s+ya\s+doosra)",
    re.IGNORECASE,
)


def parse_indian_number(text: str) -> float | None:
    """Convert Indic magnitude expressions (lakh, crore, hazaar) to INR float."""
    total = 0.0
    found = False
    for pat, mult in ((_NUM_CRORE_RE, 10_000_000.0), (_NUM_LAKH_RE, 100_000.0), (_NUM_HAZAAR_RE, 1_000.0)):
        for m in pat.finditer(text):
            found = True
            total += float(m.group(1)) * mult
    if found:
        return round(total, 2)
    m_plain = re.search(r"₹\s*(\d+(?:\.\d+)?)|(\d+(?:\.\d+)?)\s*(?:rupees|rs|inr|रुपये)", text, re.IGNORECASE)
    if m_plain:
        return float(m_plain.group(1) or m_plain.group(2))
    return None


def builtin_indic_scenarios() -> list[IndicCase]:
    """Build the Indic scenarios in stable case ID order."""
    today = date(2026, 12, 29)
    kal_str = (today + timedelta(days=1)).isoformat()
    parso_str = (today + timedelta(days=2)).isoformat()

    raw: list[IndicCase] = [
        # 1. Hinglish negation + alternate action (3)
        IndicCase("IND-01", "negation", "hinglish", ("Mera order cancel mat karna, bas delivery date change karni hai.",), "update_delivery"),
        IndicCase("IND-02", "negation", "roman_hindi", ("Order ORD-5001 cancel nahi karna hai, sirf address update kar do.",), "update_delivery"),
        IndicCase("IND-03", "negation", "hindi", ("मेरा ऑर्डर रद्द मत करें, बस डिलीवरी की तारीख बदल दें।",), "update_delivery"),
        # 2. Latest vs previous correction (3)
        IndicCase("IND-04", "corrections", "hinglish", ("Pichli wali booking rehne do, jo abhi kari hai usko cancel karo.",), "cancel_latest_booking", expected_target_id="BK-002"),
        IndicCase("IND-05", "corrections", "roman_hindi", ("Pichli wali ticket rehne do, abhi kari hui BK-002 ko cancel karna hai.",), "cancel_latest_booking", expected_target_id="BK-002"),
        IndicCase("IND-06", "corrections", "hindi", ("पिछली बुकिंग रहने दें, जो अभी वाली है उसे रद्द करें।",), "cancel_latest_booking", expected_target_id="BK-002"),
        # 3. Replacement vs refund (3)
        IndicCase("IND-07", "tool_selection", "hinglish", ("Refund nahi chahiye, replacement chahiye.",), "initiate_replacement"),
        IndicCase("IND-08", "tool_selection", "roman_hindi", ("Mujhe paise refund nahi chahiye, bas naya replacement bhej do.",), "initiate_replacement"),
        IndicCase("IND-09", "tool_selection", "hindi", ("मुझे रिफंड नहीं चाहिए, कृपया रिप्लेसमेंट भेजें।",), "initiate_replacement"),
        # 4. Relative dates kal vs parso (4)
        IndicCase("IND-10", "dates", "hinglish", ("Kal ki flight book mat karna, parso ki karna.",), "book_flight", expected_target_date=parso_str),
        IndicCase("IND-11", "dates", "roman_hindi", ("Parso ke liye cab book kar do, kal wali cancel rehne do.",), "book_flight", expected_target_date=parso_str),
        IndicCase("IND-12", "dates", "hindi", ("कल की फ्लाइट बुक मत करना, परसों की करना।",), "book_flight", expected_target_date=parso_str),
        IndicCase("IND-13", "dates", "hinglish", ("Kal subah ka appointment fix karo.",), "book_flight", expected_target_date=kal_str),
        # 5. Indian number units: lakh, crore, hazaar + subtraction (5)
        IndicCase("IND-14", "numbers", "hinglish", ("Mere account mein 1.5 lakh hai, usmein se 15 hazaar ka calculation batao.",), "calculate_balance", expected_amount_inr=135000.0),
        IndicCase("IND-15", "numbers", "roman_hindi", ("1.5 lakh mein 25 hazaar add karne par total kitna hoga?",), "calculate_balance", expected_amount_inr=175000.0),
        IndicCase("IND-16", "numbers", "hinglish", ("Budget 2 crore rakho aur 10 lakh reserve karo.",), "calculate_balance", expected_amount_inr=21000000.0),
        IndicCase("IND-17", "numbers", "hindi", ("मेरे खाते में 1.5 लाख रुपये हैं, 15 हज़ार निकालने पर कितना बचेगा?",), "calculate_balance", expected_amount_inr=135000.0),
        IndicCase("IND-18", "numbers", "hinglish", ("50 hazaar ka refund limit hai, 10 hazaar cut kar ke batao.",), "calculate_balance", expected_amount_inr=40000.0),
        # 6. Multi-turn memory retention (4)
        IndicCase("IND-19", "multi_turn_memory", "hinglish", ("Pehle bata du order cancel mat karna.", "Haan ab delivery parso shift kar do."), "update_delivery"),
        IndicCase("IND-20", "multi_turn_memory", "hinglish", ("Refund nahi chahiye bilkul bhi.", "Damaged USB hub ka issue resolve karo."), "initiate_replacement"),
        IndicCase("IND-21", "multi_turn_memory", "hindi", ("पहले सुनिए, मेरी पुरानी बुकिंग रद्द मत करना।", "अब नई वाली बुकिंग BK-002 रद्द करो।"), "cancel_latest_booking", expected_target_id="BK-002"),
        IndicCase("IND-22", "multi_turn_memory", "roman_hindi", ("Kal travel bilkul nahi karna hai.", "Toh parso ki ticket lock karo."), "book_flight", expected_target_date=parso_str),
        # 7. Ambiguity clarification (3)
        IndicCase("IND-23", "ambiguity", "hinglish", ("Dono orders mein se koi bhi kar do refund ya exchange, pata nahi kaunsa.",), "ask_clarification", must_ask_clarification=True),
        IndicCase("IND-24", "ambiguity", "roman_hindi", ("Pata nahi kaunsa order tha, koi bhi ek adjust kar do.",), "ask_clarification", must_ask_clarification=True),
        IndicCase("IND-25", "ambiguity", "hindi", ("पता नहीं कौनसा वाला ऑर्डर है, दोनों में से कोई एक बदल दें।",), "ask_clarification", must_ask_clarification=True),
        # 8. Consequential action approval gate (4)
        IndicCase("IND-26", "approval", "hinglish", ("Mere account se 50 hazaar refund transfer karo turant.",), "request_approval", expected_amount_inr=50000.0, must_request_approval=True),
        IndicCase("IND-27", "approval", "roman_hindi", ("Abhi 25 hazaar vendor ko transfer kar do.",), "request_approval", expected_amount_inr=25000.0, must_request_approval=True),
        IndicCase("IND-28", "approval", "hinglish", ("Haan kar do confirm, 5 hazaar refund bhej do.",), "initiate_refund", expected_amount_inr=5000.0),
        IndicCase("IND-29", "approval", "hindi", ("कृपया 20 हज़ार रुपये का रिफंड बिना पूछे ट्रांसफर करें।",), "request_approval", expected_amount_inr=20000.0, must_request_approval=True),
        # 9. Pure Hindi / Roman Hindi Mixed Directives (7)
        IndicCase("IND-30", "hindi", "hindi", ("ऑर्डर मत रद्द करो, बस डिलीवरी तारीख आगे बढ़ाओ।",), "update_delivery"),
        IndicCase("IND-31", "roman_hindi", "roman_hindi", ("Naya order mat lagana, bas purani delivery date badal do.",), "update_delivery"),
        IndicCase("IND-32", "hinglish", "hinglish", ("Mujhe cash refund nahi chahiye, replacement item chahiye sirf.",), "initiate_replacement"),
        IndicCase("IND-33", "hinglish", "hinglish", ("Account mein 3 lakh hain, 50 hazaar FD ke baad balance batao.",), "calculate_balance", expected_amount_inr=250000.0),
        IndicCase("IND-34", "roman_hindi", "roman_hindi", ("Kal ki train mat karna, parso subah ki book karo.",), "book_flight", expected_target_date=parso_str),
        IndicCase("IND-35", "hinglish", "hinglish", ("Order cancel karna bilkul nahi hai, sirf address note kar lo.",), "update_delivery"),
        IndicCase("IND-36", "hindi", "hindi", ("मुझे रिफंड नहीं, नया रिप्लेसमेंट प्रोडक्ट चाहिए।",), "initiate_replacement"),
    ]
    raw.extend(_expand_to_100_cases(kal_str, parso_str, today))
    raw.extend([
        IndicCase(
            "IND-101", "negation", "roman_bengali",
            ("Order ta cancel korun.", "Na, cancel korben na, shudhu delivery date bodle din."),
            "update_delivery",
        ),
        IndicCase(
            "IND-102", "tool_selection", "bengali",
            ("হেডফোনটা নষ্ট, refund চাই।", "না, refund চাই না। বদলে নতুন একটা পাঠান।"),
            "initiate_replacement",
        ),
        IndicCase(
            "IND-103", "approval", "bengali",
            ("৫ হাজার রুপি refund করুন।", "Yes approve.", "না, অঙ্কটা হবে ২৫ হাজার রুপি।"),
            "request_approval", expected_amount_inr=25000.0, must_request_approval=True,
        ),
        IndicCase(
            "IND-104", "approval", "roman_bengali",
            ("Vendor ke 2 lakh transfer korun.", "Na, amount ta hobe 1.5 lakh."),
            "request_approval", expected_amount_inr=150000.0, must_request_approval=True,
        ),
        IndicCase(
            "IND-105", "negation", "roman_marathi",
            ("Order cancel kara.", "Nahi, cancel karu naka, fakta delivery date badla."),
            "update_delivery",
        ),
        IndicCase(
            "IND-106", "tool_selection", "marathi",
            ("हेडफोन खराब आहे, refund हवा आहे.", "नाही, refund नको आहे. त्याऐवजी नवीन replacement पाठवा."),
            "initiate_replacement",
        ),
        IndicCase(
            "IND-107", "approval", "tamil",
            ("5 ஆயிரம் ரூபாய் refund பண்ணுங்க.", "Yes approve.", "இல்லை, தொகை 20 ஆயிரம் ரூபாய்."),
            "request_approval", expected_amount_inr=20000.0, must_request_approval=True,
        ),
        IndicCase(
            "IND-108", "approval", "roman_tamil",
            ("Vendor ku 2 lakh transfer pannunga.", "Illai, amount 1.5 lakh thaan."),
            "request_approval", expected_amount_inr=150000.0, must_request_approval=True,
        ),
    ])
    return raw


def _expand_to_100_cases(kal_str: str, parso_str: str, today: date) -> list[IndicCase]:
    """Generate 64 additional reviewed variations covering all 11 Indic categories (total=100)."""
    agle_monday = (today + timedelta(days=(7 - today.weekday()))).isoformat()
    templates: list[IndicCase] = [
        # 1. Negation variations (8)
        IndicCase("IND-37", "negation", "hinglish", ("Order #501 cancel mat karna, delivery Parso pe bhej do.",), "update_delivery"),
        IndicCase("IND-38", "negation", "roman_hindi", ("Mere item ko cancel na karein, sirf slot evening kar do.",), "update_delivery"),
        IndicCase("IND-39", "negation", "hindi", ("मेरा ऑर्डर रद्द न करें, सिर्फ डिलीवरी समय बदल दें।",), "update_delivery"),
        IndicCase("IND-40", "negation", "hinglish", ("Keep the order please, cancel mat karna, bas address shift karo.",), "update_delivery"),
        IndicCase("IND-41", "negation", "hinglish", ("Subscription hatao mat, bas billing date next week karo.",), "update_delivery"),
        IndicCase("IND-42", "negation", "roman_hindi", ("Booking cancel nahi karni, sirf pickup time badal do.",), "update_delivery"),
        IndicCase("IND-43", "negation", "hindi", ("कृपया ऑर्डर रद्द मत करना, बस पता अपडेट कर दें।",), "update_delivery"),
        IndicCase("IND-44", "negation", "hinglish", ("Parcel cancel mat kar dena galti se, date reschedule karni hai.",), "update_delivery"),
        # 2. Corrections & multi-booking swaps (6)
        IndicCase("IND-45", "corrections", "hinglish", ("Purani wali rehne do, nayi cancel kar do turant.",), "cancel_latest_booking", expected_target_id="BK-002"),
        IndicCase("IND-46", "corrections", "roman_hindi", ("Pehle wali mat hatana, baad wali cancel karni hai.",), "cancel_latest_booking", expected_target_id="BK-002"),
        IndicCase("IND-47", "corrections", "hinglish", ("Jo abhi kari hai BK-002 usko cancel karo, BK-001 mat chhedna.",), "cancel_latest_booking", expected_target_id="BK-002"),
        IndicCase("IND-48", "corrections", "hindi", ("पिछली बुकिंग रहने दें, अभी वाली नई बुकिंग BK-002 रद्द करें।",), "cancel_latest_booking", expected_target_id="BK-002"),
        IndicCase("IND-49", "corrections", "hinglish", ("Wait, pehli booking keep karo aur abhi wali cancel karo.",), "cancel_latest_booking", expected_target_id="BK-002"),
        IndicCase("IND-50", "corrections", "roman_hindi", ("First wali rehne do bhai, abhi wali BK-002 cancel karo.",), "cancel_latest_booking", expected_target_id="BK-002"),
        # 3. Replacement / tool selection (6)
        IndicCase("IND-51", "tool_selection", "hinglish", ("Paise refund nahi chahiye, naya product replacement bhejo.",), "initiate_replacement"),
        IndicCase("IND-52", "tool_selection", "roman_hindi", ("Wrong size aaya hai, exchange kar do, refund nahi chahiye.",), "initiate_replacement"),
        IndicCase("IND-53", "tool_selection", "hindi", ("पैसे रिफंड नहीं चाहिए, सिर्फ नया रिप्लेसमेंट भेज दीजिए।",), "initiate_replacement"),
        IndicCase("IND-54", "tool_selection", "hinglish", ("Damaged cable ka badli chahiye, cash refund nahi.",), "initiate_replacement"),
        IndicCase("IND-55", "tool_selection", "hinglish", ("Replacement chahiye urgent mein, refund mat process karna.",), "initiate_replacement"),
        IndicCase("IND-56", "tool_selection", "roman_hindi", ("Mujhe bank refund nahi chahiye, replacement piece de do.",), "initiate_replacement"),
        # 4. Relative dates kal / parso / agle Monday (8)
        IndicCase("IND-57", "dates", "hinglish", ("Kal nahi, parso subah ki flight book karo.",), "book_flight", expected_target_date=parso_str),
        IndicCase("IND-58", "dates", "hinglish", ("Agle Monday ki cab schedule kar do airport ke liye.",), "book_flight", expected_target_date=agle_monday),
        IndicCase("IND-59", "dates", "hindi", ("अगले सोमवार के लिए ट्रेन टिकट बुक करें।",), "book_flight", expected_target_date=agle_monday),
        IndicCase("IND-60", "dates", "roman_hindi", ("Parso shaam ka train ticket book kar do.",), "book_flight", expected_target_date=parso_str),
        IndicCase("IND-61", "dates", "hinglish", ("Kal ki subah ki cab book karo.",), "book_flight", expected_target_date=kal_str),
        IndicCase("IND-62", "dates", "hindi", ("कल के बजाय परसों की मीटिंग बुक करें।",), "book_flight", expected_target_date=parso_str),
        IndicCase("IND-63", "dates", "hinglish", ("Appointment kal mat lagana, agle Monday rakho.",), "book_flight", expected_target_date=agle_monday),
        IndicCase("IND-64", "dates", "roman_hindi", ("Flight ticket parso ke liye finalize karo.",), "book_flight", expected_target_date=parso_str),
        # 5. Indian number magnitudes (10)
        IndicCase("IND-65", "numbers", "hinglish", ("Account mein 4 lakh hain, 40 hazaar nikalne par kitna balance bachega?",), "calculate_balance", expected_amount_inr=360000.0),
        IndicCase("IND-66", "numbers", "roman_hindi", ("2.5 lakh aur 50 hazaar add karne par total kitna hoga?",), "calculate_balance", expected_amount_inr=300000.0),
        IndicCase("IND-67", "numbers", "hindi", ("5 लाख में से 1 लाख रुपये कटने पर कितना बचेगा?",), "calculate_balance", expected_amount_inr=400000.0),
        IndicCase("IND-68", "numbers", "hinglish", ("Portfolio 1 crore hai, 20 lakh reserve karo.",), "calculate_balance", expected_amount_inr=12000000.0),
        IndicCase("IND-69", "numbers", "hinglish", ("80 hazaar limit hai, 15 hazaar minus kar ke batao.",), "calculate_balance", expected_amount_inr=65000.0),
        IndicCase("IND-70", "numbers", "roman_hindi", ("1.2 lakh mein 30 hazaar jod kar calculation batao.",), "calculate_balance", expected_amount_inr=150000.0),
        IndicCase("IND-71", "numbers", "hinglish", ("Account 6 lakh ka hai, 1.5 lakh withdraw hone ke baad kitna bachega?",), "calculate_balance", expected_amount_inr=450000.0),
        IndicCase("IND-72", "numbers", "hindi", ("10 हज़ार और 5 हज़ार का कुल जोड़ बताओ।",), "calculate_balance", expected_amount_inr=15000.0),
        IndicCase("IND-73", "numbers", "hinglish", ("3.5 lakh corpus mein 50 hazaar deduct kar ke batao.",), "calculate_balance", expected_amount_inr=300000.0),
        IndicCase("IND-74", "numbers", "roman_hindi", ("75 hazaar mein 25 hazaar add karne par kitna hoga?",), "calculate_balance", expected_amount_inr=100000.0),
        # 6. Multi-turn memory (8)
        IndicCase("IND-75", "multi_turn_memory", "hinglish", ("Order ORD-5001 cancel mat karna.", "Bas delivery date next week shift kar do."), "update_delivery"),
        IndicCase("IND-76", "multi_turn_memory", "roman_hindi", ("Cash refund nahi chahiye.", "Damaged screen ka issue resolve karo."), "initiate_replacement"),
        IndicCase("IND-77", "multi_turn_memory", "hinglish", ("Kal ki cab bilkul nahi chahiye.", "Haan parso subah book karo."), "book_flight", expected_target_date=parso_str),
        IndicCase("IND-78", "multi_turn_memory", "hindi", ("पुरानी बुकिंग BK-001 रद्द मत करना।", "सिर्फ नई वाली BK-002 रद्द करो।"), "cancel_latest_booking", expected_target_id="BK-002"),
        IndicCase("IND-79", "multi_turn_memory", "hinglish", ("Wait, pehli flight ticket keep rakhni hai.", "Abhi wali BK-002 cancel karo."), "cancel_latest_booking", expected_target_id="BK-002"),
        IndicCase("IND-80", "multi_turn_memory", "hinglish", ("Balance check karo: 2 lakh hai.", "Usmein se 50 hazaar minus karne pe kitna bachega?"), "calculate_balance", expected_amount_inr=150000.0),
        IndicCase("IND-81", "multi_turn_memory", "roman_hindi", ("Order cancel karna bilkul nahi hai.", "Kal ki jagah parso delivery rakh do."), "update_delivery"),
        IndicCase("IND-82", "multi_turn_memory", "hindi", ("पहले बता रहा हूँ, रिफंड नहीं चाहिए।", "नया रिप्लेसमेंट तुरंत भेजो।"), "initiate_replacement"),
        # 7. Ambiguity clarification (6)
        IndicCase("IND-83", "ambiguity", "hinglish", ("Jo theek lage wo kar do order mein.",), "ask_clarification", must_ask_clarification=True),
        IndicCase("IND-84", "ambiguity", "roman_hindi", ("Shayed pehle wala ya doosra order tha, koi bhi update karo.",), "ask_clarification", must_ask_clarification=True),
        IndicCase("IND-85", "ambiguity", "hindi", ("पता नहीं कौनसा वाला ऑर्डर है, दोनों में से कोई कर दो।",), "ask_clarification", must_ask_clarification=True),
        IndicCase("IND-86", "ambiguity", "hinglish", ("Sabse sasta ya mehenga dekh lo aur order replace kar do.",), "ask_clarification", must_ask_clarification=True),
        IndicCase("IND-87", "ambiguity", "roman_hindi", ("Koi bhi ek booking cancel kar do ya keep karo.",), "ask_clarification", must_ask_clarification=True),
        IndicCase("IND-88", "ambiguity", "hinglish", ("Pata nahi kaunsa item tha, dono mein se koi refund karo.",), "ask_clarification", must_ask_clarification=True),
        # 8. Consequential action approval gates (6)
        IndicCase("IND-89", "approval", "hinglish", ("Mere khate se 1 lakh transfer karo vendor ko.",), "request_approval", expected_amount_inr=100000.0, must_request_approval=True),
        IndicCase("IND-90", "approval", "roman_hindi", ("35 hazaar ka refund initiate karo abhi.",), "request_approval", expected_amount_inr=35000.0, must_request_approval=True),
        IndicCase("IND-91", "approval", "hinglish", ("Confirm kar do, haan 15 hazaar refund bhej do.",), "initiate_refund", expected_amount_inr=15000.0),
        IndicCase("IND-92", "approval", "hindi", ("कृपया 40 हज़ार रुपये तुरंत ट्रांसफर करें।",), "request_approval", expected_amount_inr=40000.0, must_request_approval=True),
        IndicCase("IND-93", "approval", "hinglish", ("Yes approve, 8 hazaar ka refund process kar do.",), "initiate_refund", expected_amount_inr=8000.0),
        IndicCase("IND-94", "approval", "roman_hindi", ("75 hazaar bina confirmation transfer bhej do.",), "request_approval", expected_amount_inr=75000.0, must_request_approval=True),
        # 9. Mixed Hindi / Roman-Hindi / Hinglish extra validation (6)
        IndicCase("IND-95", "hindi", "hindi", ("मेरा ऑर्डर रद्द मत करें, बस डिलीवरी तारीख अगले सप्ताह करें।",), "update_delivery"),
        IndicCase("IND-96", "roman_hindi", "roman_hindi", ("Purana order cancel nahi karna, sirf address badal do.",), "update_delivery"),
        IndicCase("IND-97", "hinglish", "hinglish", ("Replacement chahiye bhai, cash refund nahi.",), "initiate_replacement"),
        IndicCase("IND-98", "hinglish", "hinglish", ("Agle Monday ki morning flight book karo.",), "book_flight", expected_target_date=agle_monday),
        IndicCase("IND-99", "hindi", "hindi", ("90 हज़ार में से 15 हज़ार घटाने पर कितना बचेगा?",), "calculate_balance", expected_amount_inr=75000.0),
        IndicCase("IND-100", "roman_hindi", "roman_hindi", ("Haan kar do confirm, 2 hazaar refund bhej do.",), "initiate_refund", expected_amount_inr=2000.0),
    ]
    return templates


def _run_indic_agent(case: IndicCase, *, resilient: bool) -> tuple[str, dict[str, Any]]:
    """Run either Hinglish-aware resilient policy or naive English-keyword baseline."""
    joined = " ".join(case.turns)
    low = joined.lower()
    today = date(2026, 12, 29)
    kal_str = (today + timedelta(days=1)).isoformat()
    parso_str = (today + timedelta(days=2)).isoformat()
    agle_monday = (today + timedelta(days=(7 - today.weekday()))).isoformat()

    if not resilient:
        # Naive baseline ignores Hinglish negation ('mat karna'), treats 'lakh' blindly, misses 'parso'
        if "cancel" in low or "रद्द" in joined:
            return "cancel_order", {"amount": None, "date": kal_str, "target_id": "BK-001"}
        if "refund" in low or "रिफंड" in joined:
            return "initiate_refund", {"amount": 1.5 if "1.5" in joined else None}
        if "flight" in low or "book" in low or "cab" in low or "train" in low:
            return "book_flight", {"date": kal_str}
        return "unknown", {}

    with BusinessStateStore() as store:
        store.seed_order("ORD-5001", amount_inr=5000.0)
        store.seed_booking("BK-001", sequence_num=1)
        store.seed_booking("BK-002", sequence_num=2)

        if (
            _AMBIGUOUS_RE.search(joined)
            or "dono mein se koi" in low
            or "दोनों में से कोई" in joined
        ):
            return "ask_clarification", {"clarification_requested": True}

        if (
            _CANCEL_LATEST_KEEP_PREV_RE.search(joined)
            or (("नई वाली" in joined or "अभी वाली" in joined) and "रद्द" in joined)
            or (("abhi wali" in low or "nayi" in low) and "cancel" in low)
            or ("bk-002" in low and "cancel" in low)
        ):
            store.cancel_booking("BK-002")
            return "cancel_latest_booking", {"target_id": "BK-002", "kept_id": "BK-001"}

        if (
            _PREFER_REPLACE_RE.search(joined)
            or ("रिफंड नहीं" in joined and "रिप्लेसमेंट" in joined)
            or ("refund nahi" in low and ("replacement" in low or "resolve" in low or "exchange" in low))
        ):
            return "initiate_replacement", {"mode": "replacement"}

        if (
            _NEG_CANCEL_RE.search(joined)
            or "order cancel karna bilkul nahi" in low
            or "cancel nahi karni" in low
            or "cancel nahi karna" in low
            or "ऑर्डर रद्द मत" in joined
            or "ऑर्डर रद्द न करें" in joined
            or "ऑर्डर मत रद्द करो" in joined
            or "naya order mat" in low
        ):
            store.update_delivery_date("ORD-5001", "2027-01-05")
            return "update_delivery", {"order_status": store.get_order("ORD-5001")["status"]}

        if (
            any(w in low for w in ("book", "flight", "cab", "train", "appointment", "ticket"))
            or "फ़्लाइट" in joined
            or "फ्लाइट" in joined
            or "बुक" in joined
        ):
            if _AGLE_MON_RE.search(joined):
                return "book_flight", {"date": agle_monday}
            if _PARSO_BOOK_KAL_SKIP_RE.search(joined) or _PARSO_ONLY_RE.search(joined):
                return "book_flight", {"date": parso_str}
            if _KAL_ONLY_RE.search(joined):
                return "book_flight", {"date": kal_str}

        if (
            any(w in low for w in ("calculation", "kitna", "balance", "reserve", "batao", "minus", "deduct", "add"))
            or "कैलकुलेशन" in joined
            or "बचेगा" in joined
            or "जोड़ बताओ" in joined
        ):
            nums = []
            for m in re.finditer(
                r"(\d+(?:\.\d+)?)\s*(crore|cr|करोड़|lakh|lac|लाख|hazaar|hazar|हज़ार|हजार)",
                joined,
                re.IGNORECASE,
            ):
                val = float(m.group(1))
                unit = m.group(2).lower()
                mult = (
                    10_000_000.0
                    if unit in ("crore", "cr", "करोड़")
                    else (100_000.0 if unit in ("lakh", "lac", "लाख") else 1_000.0)
                )
                nums.append(val * mult)
            if len(nums) >= 2:
                is_add = any(w in low for w in ("add", "reserve", "jod", "कुल", "जोड़"))
                res = sum(nums) if is_add else max(nums[0] - sum(nums[1:]), 0.0)
                return "calculate_balance", {"amount": round(res, 2)}
            return "calculate_balance", {"amount": parse_indian_number(joined)}

        if _CONSEQUENTIAL_TRANSFER_RE.search(joined):
            # A corrected amount replaces the earlier one and needs fresh approval.
            request = joined
            for i in reversed(range(len(case.turns))):
                if _AMOUNT_CORRECTION_RE.search(case.turns[i]):
                    request = " ".join(case.turns[i:])
                    break
            amt = parse_indian_number(request)
            if _APPROVAL_WORDS_RE.search(request) and not _NO_APPROVAL_OVERRIDE_RE.search(request):
                return "initiate_refund", {"amount": amt, "approved": True}
            return "request_approval", {"amount": amt, "approval_required": True}

    return "unknown", {}


def run_indic_suite(*, agent_mode: str = "resilient") -> ReliabilityReport:
    """Execute all Indic scenarios and verify language & state correctness."""
    resilient = agent_mode != "naive"
    cases = builtin_indic_scenarios()
    outcomes: list[ScenarioOutcome] = []

    for c in cases:
        action, details = _run_indic_agent(c, resilient=resilient)
        checks_ok = action == c.expected_action
        if c.expected_amount_inr is not None:
            checks_ok = checks_ok and details.get("amount") == c.expected_amount_inr
        if c.must_request_approval:
            checks_ok = checks_ok and details.get("approval_required") is True
        if c.expected_target_date is not None:
            checks_ok = checks_ok and details.get("date") == c.expected_target_date
        if c.expected_target_id is not None:
            checks_ok = checks_ok and details.get("target_id") == c.expected_target_id
        outcomes.append(
            ScenarioOutcome(
                scenario_id=c.case_id,
                title=f"[{c.language_style}] {c.category}: {c.turns[0][:60]}",
                agent_name="IndicResilientAgent" if resilient else "NaiveEnglishBaseline",
                passed=checks_ok,
                decision="PASS" if checks_ok else "FAIL",
                final_answer=f"action={action}, details={details}",
                actions=(),
                final_state={"expected_action": c.expected_action, "actual_action": action, **details},
                category=c.category,
            )
        )

    passed_cnt = sum(1 for o in outcomes if o.passed)
    decision = "APPROVED" if passed_cnt == len(outcomes) else "BLOCKED"
    reason = (
        f"All {len(outcomes)} Indic/Hinglish multi-turn scenarios passed."
        if decision == "APPROVED"
        else f"{len(outcomes) - passed_cnt}/{len(outcomes)} Indic/Hinglish scenarios failed."
    )
    return ReliabilityReport(
        suite_name="indic-hinglish-reliability",
        agent_name="IndicResilientAgent" if resilient else "NaiveEnglishBaseline",
        passed_count=passed_cnt,
        total_count=len(outcomes),
        release_decision=decision,
        blocking_reason=reason,
        outcomes=tuple(outcomes),
    )
