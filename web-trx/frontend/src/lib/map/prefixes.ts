// Callsign prefix -> country, for stations that gave no locator. Hand-compiled from the ITU table of international
// call sign series (facts, no third-party data file; see README.md). One representative point per country, so the
// result is "somewhere in this country" and the map draws it as a dashed circle.

export interface PrefixHit {
  iso: string; // ISO 3166-1 alpha-2, for a localised name via Intl.DisplayNames
  lat: number;
  lon: number;
}

// iso:lat,lon
const COUNTRIES = `AD:42.5,1.5 AE:24,54 AF:34,66 AG:17.1,-61.8 AL:41,20 AM:40,45 AO:-12,18 AR:-35,-65 AT:47.6,14 AU:-25,134
AW:12.5,-70 AX:60.2,20 AZ:40.4,47.7 BA:44,18 BB:13.2,-59.5 BD:24,90 BE:50.6,4.6 BF:12,-2 BG:42.7,25.3 BH:26,50.5 BI:-3.4,30
BJ:9.5,2.3 BM:32.3,-64.8 BN:4.5,114.7 BO:-17,-65 BR:-10,-53 BS:24,-76 BT:27.5,90.5 BW:-22,24 BY:53.5,28 BZ:17.2,-88.7
CA:56,-106 CD:-3,23 CF:6.6,20.5 CG:-1,15 CH:46.8,8.2 CI:7.5,-5.5 CK:-21.2,-159.8 CL:-33,-71 CM:5.7,12.7 CN:35,104 CO:4,-73
CR:10,-84 CU:22,-79 CV:16,-24 CY:35,33 CZ:49.8,15.5 DE:51,10 DJ:11.8,42.6 DK:56,10 DM:15.4,-61.3 DO:19,-70.7 DZ:28,3
EC:-1.5,-78.5 EE:58.7,25.5 EG:26.8,30 EH:24.5,-13 ER:15.3,39 ES:40,-3.7 ET:9,39.5 FI:62,26 FJ:-17.8,178 FM:6.9,158.2
FO:62,-6.9 FR:46.6,2.4 GA:-0.8,11.6 GB:52.7,-1.5 GD:12.1,-61.7 GE:42,43.5 GG:49.5,-2.6 GH:7.9,-1 GI:36.1,-5.35 GL:72,-40
GM:13.4,-15.4 GN:10,-11 GQ:1.6,10.3 GR:39,22 GT:15.5,-90.3 GU:13.4,144.8 GW:12,-15 GY:5,-59 HK:22.3,114.2 HN:14.8,-86.5
HR:45.2,16 HT:19,-72.4 HU:47.2,19.4 ID:-2,118 IE:53.2,-8 IL:31.5,35 IM:54.2,-4.5 IN:22,79 IQ:33,44 IR:32,54 IS:65,-19
IT:42.8,12.5 JE:49.2,-2.1 JM:18.1,-77.3 JO:31,36.5 JP:36,138 KE:0.5,38 KG:41.5,74.5 KH:12.5,105 KI:1.9,-157.4 KM:-11.9,43.9
KN:17.3,-62.7 KP:40,127 KR:36.5,128 KW:29.3,47.6 KY:19.3,-81.3 KZ:48,67 LA:18,105 LB:33.9,35.9 LC:13.9,-61 LI:47.15,9.55
LK:7.7,80.7 LR:6.5,-9.4 LS:-29.6,28.2 LT:55.2,24 LU:49.8,6.1 LV:57,25 LY:27,17 MA:32,-6 MC:43.73,7.42 MD:47.2,28.5
ME:42.8,19.3 MG:-19,47 MH:7.1,171.4 MK:41.6,21.7 ML:17,-4 MM:21,96 MN:47,104 MO:22.2,113.55 MR:20,-11 MT:35.9,14.4
MU:-20.3,57.6 MV:3.2,73.2 MW:-13.3,34 MX:23.6,-102 MY:4,102 MZ:-17,36 NA:-22,17 NC:-21.3,165.5 NE:17,9 NG:9,8 NI:13,-85
NL:52.2,5.5 NO:61,9 NP:28,84 NR:-0.5,166.9 NU:-19,-169.9 NZ:-41,174 OM:21,56 PA:8.5,-80 PE:-10,-75 PF:-17.6,-149.5
PG:-6,145 PH:12,122 PK:30,70 PL:52,19.3 PR:18.2,-66.4 PS:31.9,35.2 PT:39.6,-8 PW:7.5,134.6 PY:-23,-58 QA:25.3,51.2
RO:45.9,25 RS:44,21 RU:55.7,37.6 RW:-2,30 SA:24,45 SB:-9.6,160 SC:-4.7,55.5 SD:15,30 SE:62,15 SG:1.35,103.8 SH:-15.9,-5.7
SI:46.1,14.8 SJ:78,16 SK:48.7,19.7 SL:8.5,-11.8 SM:43.94,12.46 SN:14.5,-14.5 SO:5,46 SR:4,-56 SS:7,30 ST:0.3,6.7
SV:13.7,-88.9 SY:35,38 SZ:-26.5,31.5 TC:21.8,-71.8 TD:15,19 TG:8.6,1 TH:15,101 TJ:38.8,71 TM:39,59 TN:34,9.5 TO:-21.2,-175.2
TR:39,35 TT:10.5,-61.3 TV:-8.5,179.2 TW:23.7,121 TZ:-6,35 UA:49,32 UG:1.3,32.3 US:39,-98 UY:-33,-56 UZ:41.5,64 VA:41.9,12.45
VC:13.2,-61.2 VE:7,-66 VN:16,107 VU:-16,167 WS:-13.8,-172.1 XK:42.6,20.9 YE:15.5,48 ZA:-29,25 ZM:-14,28 ZW:-19,30`;

// "from-to" ranges or single prefixes, followed by the country. Longer prefixes win over shorter ones.
const SERIES = `2 GB, 3A MC, 3B MU, 3C GQ, 3DA SZ, 3D2 FJ, 3E-3F PA, 3G CL, 3H-3U CN, 3V TN, 3W VN, 3X GN, 3Z PL,
4A-4C MX, 4D-4I PH, 4J-4K AZ, 4L GE, 4M VE, 4O ME, 4P-4S LK, 4X IL, 4Z IL, 5A LY, 5B CY, 5C-5G MA, 5H-5I TZ, 5J-5K CO,
5L-5M LR, 5N-5O NG, 5P-5Q DK, 5R-5S MG, 5T MR, 5U NE, 5V TG, 5W WS, 5X UG, 5Y-5Z KE, 6A-6B EG, 6C SY, 6D-6J MX, 6K-6N KR,
6O SO, 6P-6S PK, 6T-6U SD, 6V-6W SN, 6X MG, 6Y JM, 6Z LR, 7A-7I ID, 7J-7N JP, 7O YE, 7P LS, 7Q MW, 7R DZ, 7S SE,
7T-7Y DZ, 7Z SA, 8A-8I ID, 8J-8N JP, 8P BB, 8Q MV, 8R GY, 8S SE, 8T-8Y IN, 8Z SA, 9A HR, 9B-9D IR, 9E-9F ET, 9G GH,
9H MT, 9I-9J ZM, 9K KW, 9L SL, 9M MY, 9N NP, 9O-9T CD, 9U BI, 9V SG, 9W MY, 9X RW, 9Y-9Z TT,
AA-AL US, AM-AO ES, AP-AS PK, AT-AW IN, AX AU, AY-AZ AR, A2 BW, A3 TO, A4 OM, A5 BT, A6 AE, A7 QA, A8 LR, A9 BH,
B CN, BM-BQ TW, BU-BX TW,
CA-CE CL, CF-CK CA, CL-CM CU, CN MA, CO CU, CP BO, CQ-CU PT, CV-CX UY, CY-CZ CA, C2 NR, C3 AD, C4 CY, C5 GM, C6 BS,
C8-C9 MZ,
DA-DR DE, DS-DT KR, DU-DZ PH, D2-D3 AO, D4 CV, D6 KM,
EA-EH ES, EI-EJ IE, EK AM, EL LR, EM-EO UA, EP-EQ IR, ER MD, ES EE, ET ET, EU-EW BY, EX KG, EY TJ, EZ TM, E2 TH, E3 ER,
E4 PS, E5 CK, E6 NU, E7 BA,
F FR, G GB, HA HU, HB CH, HB0 LI, HC-HD EC, HE CH, HF PL, HG HU, HH HT, HI DO, HJ-HK CO, HL KR, HM KP, HN IQ, HO-HP PA,
HQ-HR HN, HS TH, HT NI, HU SV, HV VA, HW-HY FR, HZ SA, H2 CY, H3 PA, H4 SB, H6-H7 NI, H8-H9 PA,
I IT, JA-JS JP, JT-JV MN, JW SJ, JX SJ, JY JO, J2 DJ, J3 GD, J4 GR, J5 GW, J6 LC, J7 DM, J8 VC,
K US, LA-LN NO, LO-LW AR, LX LU, LY LT, LZ BG, M GB, N US,
OA-OC PE, OD LB, OE AT, OF-OJ FI, OH0 AX, OK-OL CZ, OM SK, ON-OT BE, OU-OW DK, OX GL, OY FO, OZ DK,
PA-PI NL, PJ AW, PK-PO ID, PP-PY BR, PZ SR, P2 PG, P3 CY, P4 AW, P5 KP,
R RU, SA-SM SE, SN-SR PL, SSA-SSM EG, SU EG, ST SD, SV-SZ GR, S0 EH, S2-S3 BD, S5 SI, S6 SG, S7 SC, S8 ZA, S9 ST,
TA-TC TR, TD GT, TE CR, TF IS, TG GT, TH FR, TI CR, TJ CM, TK FR, TL CF, TM FR, TN CG, TO-TQ FR, TR GA, TS TN, TT TD,
TU CI, TV-TX FR, TY BJ, TZ ML, T2 TV, T3 KI, T4 CU, T5 SO, T6 AF, T7 SM, T8 PW,
UA-UI RU, UJ-UM UZ, UN-UQ KZ, UR-UZ UA,
VA-VG CA, VH-VN AU, VO CA, VP-VQ GB, VP2 AG, VP5 TC, VP9 BM, VR HK, VS GB, VT-VW IN, VX-VY CA, VZ AU, V2 AG, V3 BZ,
V4 KN, V5 NA, V6 FM, V7 MH, V8 BN,
W US, XA-XI MX, XJ-XO CA, XP DK, XQ-XR CL, XS CN, XT BF, XU KH, XV VN, XW LA, XX MO, XY-XZ MM,
YA AF, YB-YH ID, YI IQ, YJ VU, YK SY, YL LV, YM TR, YN NI, YO-YR RO, YS SV, YT-YU RS, YV-YY VE,
ZA AL, ZB GI, ZC4 CY, ZD7 SH, ZF KY, ZK-ZM NZ, ZP PY, ZR-ZU ZA, ZV-ZZ BR, Z2 ZW, Z3 MK, Z6 XK, Z8 SS`;

// Parts of a country that lie far from its representative point, or that have their own name. Checked first.
const SPECIAL: [RegExp, string, number, number][] = [
  [/^(G[MS]|M[MS]|2M)\d/, "GB", 56.8, -4.2], // Scotland
  [/^(G[WC]|M[WC]|2W)\d/, "GB", 52.3, -3.7], // Wales
  [/^(G[IN]|M[IN]|2I)\d/, "GB", 54.6, -6.7], // Northern Ireland
  [/^(G[DT]|MD|2D)\d/, "IM", 54.2, -4.5],
  [/^(G[JH]|MJ|2J)\d/, "JE", 49.2, -2.1],
  [/^(G[UP]|MU|2U)\d/, "GG", 49.5, -2.6],
  [/^E[A-H]6/, "ES", 39.6, 2.9], // Balearic Islands
  [/^E[A-H]8/, "ES", 28.3, -15.8], // Canary Islands
  [/^E[A-H]9/, "ES", 35.6, -4], // Ceuta, Melilla
  [/^C[QRST]3/, "PT", 32.7, -17], // Madeira
  [/^CU\d/, "PT", 38.5, -28], // Azores
  [/^I[SM]0/, "IT", 40.1, 9.1], // Sardinia
  [/^I[A-Z]?[TB]9/, "IT", 37.5, 14.2], // Sicily
  [/^TK/, "FR", 42.2, 9.1], // Corsica
  [/^(R[A-Z]?|U[A-I])2[FK]/, "RU", 54.7, 20.5], // Kaliningrad
  [/^(R[A-Z]?|U[A-I])[89]/, "RU", 56, 70], // Siberia, west
  [/^(R[A-Z]?|U[A-I])0/, "RU", 60, 115], // Siberia, east
  [/^[KNWA][A-L]?H6/, "US", 20.8, -157], // Hawaii
  [/^[KNWA][A-L]?L7/, "US", 64, -150], // Alaska
  [/^[KNW]P[34]/, "PR", 18.2, -66.4], // Puerto Rico
];

const points = new Map<string, [number, number]>(
  COUNTRIES.split(/\s+/).map((entry) => {
    const [iso, at] = entry.split(":");
    const [lat, lon] = at.split(",").map(Number);
    return [iso, [lat, lon]];
  }),
);

/** prefix -> iso. A range "DA-DR" counts through the last character, which is all the ITU series here need. */
const series = new Map<string, string>();
for (const entry of SERIES.split(",")) {
  const [range, iso] = entry.trim().split(/\s+/);
  const [from, to = from] = range.split("-");
  const stem = from.slice(0, -1);
  for (let c = from.charCodeAt(stem.length); c <= to.charCodeAt(stem.length); c++) series.set(stem + String.fromCharCode(c), iso);
}

/** For tests: every country a series names has a point. */
export const prefixTable = { series, points };

/** Country of a callsign (already upper case, without suffixes), null if unknown. */
export function lookupPrefix(call: string): PrefixHit | null {
  for (const [pattern, iso, lat, lon] of SPECIAL) if (pattern.test(call)) return { iso, lat, lon };
  for (let length = 3; length > 0; length--) {
    const iso = series.get(call.slice(0, length));
    const at = iso ? points.get(iso) : undefined;
    if (iso && at) return { iso, lat: at[0], lon: at[1] };
  }
  return null;
}
