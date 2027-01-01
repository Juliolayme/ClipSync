"""What may be sensitive in a copied text.

Between the quotes is docs/v1/sensitive_rules.json as it is, which the Android app uses too. A test compares them;
here it is Python, so that every kind of package carries it by itself.
"""
import json

RULES = json.loads(r'''
{
 "about": [
  "What may be sensitive in a copied text: one-time codes, card numbers, keys. Used by both apps and by nothing else.",
  "Edit this file only on purpose: every pattern has examples in sensitive_vectors.json.",
  "Every pattern is the same in Python's re (no flags) and in JavaScript (flag u, and g where all matches are wanted). {words} and the like stand for the entry with that name, put there as it is.",
  "1. A text longer than max_chars (code points) is not looked at.",
  "2. key: if one of the patterns is found in the text as it is, the kind is key.",
  "3. fold: lower case, then NFD, then take marks away, then đ becomes d.",
  "4. card: each of numbers is looked for in the folded text, all matches, group 1. Its digits alone have to match one of kinds, whole, and have a right Luhn sum. Numbers that begin at the same place count as one, and it is right if one of them is. If a number has the digits of one of kinds but a wrong sum, the text is a list of other numbers, and there is no card in it. around is the near characters before it and after it, each looked at by itself. If not is in there, or label at the end of what is before it, it is no card. If words is in there, it is one. Otherwise it is one only when that kind says alone, and every number found is right, and no other is in there, and the number (group 1) has at least half the characters of its line without the space around the line.",
  "5. otp: in the folded text every run of spaces becomes one space. If never is found, it is none. Each pattern of blank is replaced everywhere by '; ', one after the other. Then it is one if one of direct is found. It is also one if one of found is found, unless codes finds two numbers with different digits, all matches, group 1: then nobody can say which is the code, and most often none is.",
  "6. The first kind found counts, in the order key, card, otp."
 ],
 "max_chars": 4000,
 "fold": {
  "marks": "[\\u0300-\\u036f]+",
  "spaces": "[\\t\\n\\r \\u00a0\\u2000-\\u200a\\u202f\\u3000]+"
 },
 "key": [
  "-----BEGIN (?:[A-Z0-9]{1,12} ){0,3}PRIVATE KEY(?: BLOCK)?-----",
  "(?:^|[^A-Za-z0-9_-])(?:AKIA|ASIA)[A-Z0-9]{16}(?![A-Za-z0-9_-])",
  "(?:^|[^A-Za-z0-9_-])(?:gh[pousr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{50})",
  "(?:^|[^A-Za-z0-9_-])sk-(?:[a-z0-9]{2,12}-){0,3}(?=[A-Za-z_]{0,40}[0-9])[A-Za-z0-9_]{20}",
  "(?:^|[^A-Za-z0-9_-])sk-(?=[A-Za-z_-]{0,60}[0-9])(?=[a-z0-9_-]{0,60}[A-Z])[A-Za-z0-9_-]{40}",
  "(?:^|[^A-Za-z0-9_-])[sr]k_live_[A-Za-z0-9]{16}",
  "(?:^|[^A-Za-z0-9_-])xox[abeoprs]-[0-9]{6,}-[A-Za-z0-9-]{10}",
  "(?:^|[^A-Za-z0-9_-])AIza[A-Za-z0-9_-]{35}(?![A-Za-z0-9_-])",
  "(?:^|[^A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{10,}\\.eyJ[A-Za-z0-9_-]{10,}\\.[A-Za-z0-9_-]{16}"
 ],
 "card": {
  "near": 40,
  "numbers": [
   "(?:^|[^0-9a-z.,/_+*#$%-])([0-9]{13,19})(?![0-9a-z_%]|[.,/-][0-9a-z])",
   "(?:^|[^0-9a-z.,/_+*#$%-])([0-9]{4}(?:[ \\u00a0-][0-9]{4}){3})(?![0-9a-z_%]|[.,/-][0-9a-z]|[ \\u00a0][0-9]{4})",
   "(?:^|[^0-9a-z.,/_+*#$%-])([0-9]{4}(?:[ \\u00a0-][0-9]{4}){3}[ \\u00a0-][0-9]{3})(?![0-9a-z_%]|[.,/-][0-9a-z])",
   "(?:^|[^0-9a-z.,/_+*#$%-])([0-9]{4}[ \\u00a0-][0-9]{6}[ \\u00a0-][0-9]{4,5})(?![0-9a-z_%]|[.,/-][0-9a-z])"
  ],
  "kinds": [
   {"name": "Visa", "digits": "4(?:[0-9]{15}|[0-9]{18})", "alone": true},
   {"name": "Visa, older", "digits": "4[0-9]{12}", "alone": false},
   {"name": "Mastercard", "digits": "(?:5[1-5][0-9]{2}|222[1-9]|22[3-9][0-9]|2[3-6][0-9]{2}|27[01][0-9]|2720)[0-9]{12}", "alone": true},
   {"name": "American Express", "digits": "3[47][0-9]{13}", "alone": true},
   {"name": "JCB", "digits": "35(?:2[89]|[3-8][0-9])[0-9]{12}", "alone": true},
   {"name": "Discover", "digits": "(?:6011|64[4-9][0-9]|65[0-9]{2})[0-9]{12}", "alone": true},
   {"name": "UnionPay", "digits": "62[0-9]{14}(?:[0-9]{3})?", "alone": true},
   {"name": "Napas", "digits": "9704[0-9]{12}(?:[0-9]{3})?", "alone": true},
   {"name": "Diners Club", "digits": "(?:30[0-5]|3[689][0-9])[0-9]{11}", "alone": false}
  ],
  "words": "(?:^|[^0-9a-z_])(?:the tin dung|the ghi no|the ngan hang|the atm|so the|visa|master ?card|credit card|debit card|card number|card no|card num|cardnumber|napas|jcb|amex|american express|union ?pay|diners)(?![0-9a-z_])",
  "not": "(?:^|[^0-9a-z_])(?:the cao|ma the cao|the qua tang|the thanh vien|the (?:bao hiem|bhyt|sinh vien|hoc sinh|thu vien|nhan vien|giu xe|gui xe|tich diem|can cuoc|xe buyt)|bhyt|bhxh|gift card|member card|library card|insurance card|loyalty|membership|licen[cs]e|passport|ho chieu|imei|iccid)(?![0-9a-z_])",
  "label": "(?:^|[^0-9a-z_])(?:order|tracking|van don|don hang|ma don|invoice|hoa don|serial|barcode|ma vach|stk|tk|so tai khoan|account|ma giao dich|ma gd|ma tham chieu|ma chuan chi|transaction|trans|ref|reference|hop dong|contract|ma kh|ma khach hang|ma thanh toan|booking|ticket|id)(?: (?:so|no|number|id|code|la|is))?[ :.#()-]{0,4}$",
  "other": "(?:^|[^0-9a-z_])(?:order|tracking|van don|don hang|ma don|don|invoice|hoa don|serial|s/n|barcode|ma vach|isbn|ean|upc|stk|tk|tai khoan|account|acct|ma giao dich|transaction|giao dich|ref|reference|ma so|so hop dong|hop dong|contract|ma sp|ma san pham|mst|cccd|bill|booking|ticket|ma ve|ma kh|ma khach hang|id)(?![0-9a-z_])"
 },
 "otp": {
  "never": "(?:^|[^0-9a-z_])(?:(?:meeting id|id cuoc hop|webinar id|zoom\\.us|dau so|short ?code|tong so (?:otp|ma)|codes (?:sent|delivered|requested)|(?:otp|code) messages|luot gui|traceback|rfc [0-9]{3,4}|docker run|random\\.[a-z]+)(?![0-9a-z_])|#include <|def [a-z_0-9]+\\(|insert into [a-z_.]+ ?\\(|select [^;]{1,80} from [a-z_.]+ (?:where|order by|group by|limit) )",
  "blank": [
   "https?://[^ <>\\u0022]+",
   "[a-z0-9._%+-]{1,64}@[a-z0-9-]{1,63}\\.[a-z0-9.-]{1,80}",
   "[0-9]{1,4}[/.-][0-9]{1,2}[/.-][0-9]{1,4}(?![0-9])",
   "[0-9]{1,2}[:h][0-9]{2}(?::[0-9]{2})?(?![0-9])",
   "(?:\\+?84|0)[ .-]?[0-9]{2,3}[ .-]?[0-9]{3}[ .-]?[0-9]{3,4}(?![0-9])",
   "(?:1800|1900)[ .-]?[0-9]{2,4}(?:[ .-]?[0-9]{2,4})?(?![0-9])",
   "[0-9]{1,4}(?:[ .,][0-9]{3,4}){2,}(?![0-9])",
   "(?:[$\\u20ab\\u20ac\\u00a3\\u00a5]|(?:^|[^0-9a-z_])(?:vnd|usd|eur)) ?[0-9][0-9.,]{0,20}",
   "[0-9][0-9.,]{0,20} ?(?:[$%\\u20ab\\u20ac\\u00a3\\u00a5]|(?:{money})(?![0-9a-z_])(?!['\\u2019]))",
   "(?:^|[^0-9a-z_])id[\\u0022' ]{0,2}[:=#]{0,2} ?[0-9]+",
   "[a-z0-9_]\\([0-9]+",
   "(?:^|[^0-9a-z_])(?:gui|tu|to|from) [0-9]{4,5}(?![0-9])",
   "(?:^|[^0-9a-z_])(?:{labels})(?: (?:so|hang|no|number|id|code|la|is))?[ :.()-]{0,3}(?:[a-z]{1,6}-?)?[0-9]+"
  ],
  "labels": "don hang|ma don|van don|don|order|hoa don|invoice|receipt|bill|booking|reservation|ma dat (?:cho|phong|ve)|ticket|case|tracking|reference|ref|so tai khoan|stk|tk|acct|account (?:number|no)|ma giao dich|ma gd|so hop dong|hop dong|contract|cccd|cmnd|ma so thue|mst|so may|imei|serial|ma (?:sp|san pham|hang|kh|khach hang|nv|nhan vien|sv|sinh vien|buu chinh|buu dien|giam gia|uu dai|khuyen mai)|mssv|sku|model|zip|zip code|postal code|postcode|discount code|promo code|coupon|voucher|phong|room|can ho|so nha|duoi|ket thuc (?:bang|la)|ho so|ma loi|loi|error|user|uid|trace|du an|project|tong|tong cong|chuyen luon|gia|gia goi|giai|tan cung(?: (?:la|bang))?|so cuoi|ending(?: (?:in|with))?|ends (?:in|with)|nam|year|version|phien ban|port|build|dong|line|trang|page|pr|issue",
  "money": "d|vnd|dong|nghin|ngan|trieu|ty|usd|eur|dollars?",
  "units": "ma otp|ma xac thuc|otp messages?|otp moi|kwh|won|stars?|words?|d|vnd|dong|nghin|ngan|trieu|ty|usd|eur|dollars?|k|giay|phut|gio|tuan|thang|nam|nguoi|lan|luot|view|views|ky tu|chu so|cai|chiec|san pham|tin|diem|met|km|kg|gram|g|ml|mb|gb|kb|px|ms|seconds?|minutes?|hours?|days|weeks?|months?|years?|people|users?|times|digits?|characters?|items?|points?|steps?",
  "words": "otp|2fa code|ma (?:so )?xac (?:nhan|minh|thuc)(?! (?:dat|don|booking|ve|van don))|ma (?:so )?(?:dang nhap|kich hoat|bao mat|dung (?:mot|1) lan)|mat khau (?:dung )?(?:mot|1) lan|(?:verification|verify|confirmation|authentication|authenticator|security|activation|login|log-in|sign-in|signin|sms|two-factor|2-step|one-time|onetime|one time) (?:use )?(?:code|pin|passcode|password)(?! for (?:your )?(?:order|booking|reservation))|passcode|(?:whatsapp|telegram|apple id) code|your (?:apple id|apple|google|facebook|instagram|whatsapp|telegram|discord|tiktok|twitter|microsoft|steam|netflix|paypal|amazon|uber|grab|viber|signal|linkedin|snapchat|zalo|shopee|lazada|tiki|momo)(?: [a-z]{2,12}){0,2} code",
  "six": "(?:(?:g-|fb-)?(?![0-9]*000(?![0-9])|999999)[0-9]{6}|[0-9]{3}[ -][0-9]{3})",
  "any": "(?:(?:g-|fb-)?(?!(?:19|20)[0-9]{2}(?![0-9])|[0-9]*000(?![0-9]))[0-9]{4,8}|[0-9]{3}[ -][0-9]{3}|[0-9]{4} [0-9]{4})",
  "codes": "(?:^|[^0-9a-z.,/_+*#$%-])([0-9]{3}[ -][0-9]{3}(?![0-9])|(?!(?:19|20)[0-9]{2}(?![0-9])|[0-9]*000(?![0-9]))[0-9]{4,})(?![0-9a-z_%]|[.,][0-9]|[:/-][0-9a-z])",
  "direct": [
   "(?:^|[^0-9a-z_])(?:{words})(?![0-9a-z_])(?:[ :=(*\\u0022'\\u201c\\u2018<\\[-]|(?:cua|ban|quy|khach|anh|chi|em|la|is|your|code|cho|giao|dich|tai|khoan|account|nay|this)(?![0-9a-z_])){1,16}{six}(?![0-9a-z_%]|[.,][0-9]|[:/-][0-9a-z]| ?(?:{units})(?![0-9a-z_'\\u2019])| ?[0-9])",
   "(?:^|[^0-9a-z.,/_+*#$%-]){six} (?:la|is)(?:[^0-9.!?;]|\\.(?=[a-z])){0,40}?[^0-9a-z_](?:{words})(?![0-9a-z_])"
  ],
  "found": [
   "(?:^|[^0-9a-z_])(?:{words})(?![0-9a-z_])(?:[^.!?;]|\\.(?=[a-z])){0,60}?[^0-9a-z.,/_+*#$%-]{six}(?![0-9a-z_%]|[.,][0-9]|[:/-][0-9a-z]| ?(?:{units})(?![0-9a-z_'\\u2019]))",
   "(?:^|[^0-9a-z_])(?:{words})(?![0-9a-z_])[^\\u0000]{0,60}?(?:: ?|[^0-9a-z_](?:la|is|code|ma|otp|nhap|enter|use) ){six}(?![0-9a-z_%]|[.,][0-9]|[:/-][0-9a-z]| ?(?:{units})(?![0-9a-z_'\\u2019]))",
   "(?:^|[^0-9a-z_])(?:use|enter|nhap|dung) (?:this |the )?(?:code|ma) {any}(?![0-9a-z_%]|[.,][0-9]|[:/-][0-9a-z]| ?(?:{units})(?![0-9a-z_'\\u2019]))[^\\u0000]{0,80}?[^0-9a-z_](?:{words})(?![0-9a-z_])",
   "^[^0-9a-z]{0,8}{six}(?= )(?![0-9a-z_%]|[.,][0-9]|[:/-][0-9a-z]| ?(?:{units})(?![0-9a-z_'\\u2019]))[^\\u0000]{0,40}?[^0-9a-z_](?:{words})(?![0-9a-z_])",
   "(?:^|[^0-9a-z.,/_+*#$%-]){six}(?![0-9a-z_%]|[.,][0-9]|[:/-][0-9a-z]| ?(?:{units})(?![0-9a-z_'\\u2019]))(?:(?:[^.!?;]|\\.(?=[a-z])){0,40}?[^0-9a-z_](?:as|to|de|for)(?:[^.!?;]|\\.(?=[a-z])){0,20}?[^0-9a-z_]|[ )\"'*-]{1,3})(?:{words})(?![0-9a-z_])",
   "(?:^|[^0-9a-z_])(?:{words})(?![0-9a-z_])(?:(?:[ :=(*\\u0022'\\u201c\\u2018<\\[-]|(?:cua|ban|quy|khach|anh|chi|em|la|is|your|code|cho|giao|dich|tai|khoan|account|nay|this)(?![0-9a-z_])){1,16}|(?:[^0-9,.!?;]|\\.(?=[a-z])){0,40}?(?:: ?| (?:la|is) ))[(\\u0022'*]?{any}(?![0-9a-z_%]|[.,][0-9]|[:/-][0-9a-z]| ?(?:{units})(?![0-9a-z_'\\u2019]))",
   "(?:^|[^0-9a-z.,/_+*#$%-]){any} (?:la|is|as|to)(?:[^0-9.!?;]|\\.(?=[a-z])){0,40}?[^0-9a-z_](?:{words})(?![0-9a-z_])"
  ]
 }
}
''')
