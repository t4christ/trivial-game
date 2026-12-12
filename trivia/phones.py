"""Nigerian mobile numbers, stored everywhere as 2348031234567."""
import phonenumbers


def normalise_phone(raw):
    """Return the number as 234XXXXXXXXXX, or None if it is not a Nigerian mobile."""
    raw = str(raw or '').strip()
    if raw.endswith('.0'):  # Excel turns numbers into decimals
        raw = raw[:-2]
    digits = ''.join(ch for ch in raw if ch.isdigit())
    if digits.startswith('234'):
        digits = digits[3:]
    digits = digits.lstrip('0')
    if len(digits) != 10:
        return None
    try:
        number = phonenumbers.parse('+234' + digits)
    except phonenumbers.NumberParseException:
        return None
    if not phonenumbers.is_valid_number(number):
        return None
    if phonenumbers.number_type(number) not in (
        phonenumbers.PhoneNumberType.MOBILE, phonenumbers.PhoneNumberType.FIXED_LINE_OR_MOBILE,
    ):
        return None
    return '234' + digits


def local_format(phone):
    """2348031234567 -> 0803 123 4567"""
    phone = phone or ''
    if len(phone) == 13 and phone.startswith('234'):
        return '0%s %s %s' % (phone[3:6], phone[6:9], phone[9:])
    return phone
