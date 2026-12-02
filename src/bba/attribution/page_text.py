"""English and Thai text of the ranking page, with the language switch.

Every reader-facing sentence of the page lives here, so the two languages
are edited side by side. The English follows ASD-STE100 (short sentences,
active voice, one idea each); the Thai was written for the same reader and
audited with the kien-thai rules. Values are HTML fragments: callers escape
every dynamic string before it is formatted in.

The page carries both languages; ``LANG_STYLE`` hides the one not selected
and ``LANG_SWITCH`` / ``LANG_SCRIPT`` add the button that changes it.
Text outside a :func:`bi` span (names, codes, numbers) shows in both.
"""

from __future__ import annotations

from typing import NamedTuple

from bba.attribution.doctor_list import MIN_EVENTS_TO_FLAG


class Bilingual(NamedTuple):
    en: str
    th: str


def bi(text: Bilingual | str) -> str:
    """Both languages as spans; a plain string shows unchanged in both."""
    if isinstance(text, str):
        return text
    return (
        f'<span class="i18n" lang="en">{text.en}</span>'
        f'<span class="i18n" lang="th">{text.th}</span>'
    )


def plain(text: Bilingual | str) -> str:
    """One line for places that cannot hold spans (the ``<title>``)."""
    return text if isinstance(text, str) else f"{text.en} | {text.th}"


LANG_STYLE = """
html[data-lang="en"] .i18n[lang="th"], html[data-lang="th"] .i18n[lang="en"] {
  display: none; }
.lang-switch { position: sticky; top: 0; display: flex; gap: 0.4rem;
  justify-content: flex-end; padding: 0.5rem 0; background: #fff; }
.lang-switch button { font: inherit; font-size: 0.85rem; cursor: pointer;
  padding: 0.25rem 0.8rem; border: 1px solid #cbd5e0; border-radius: 999px;
  background: #edf2f7; color: #1a202c; }
.lang-switch button[aria-pressed="true"] { background: #2c5282; color: #fff;
  border-color: #2c5282; }
ul.notes { background: #fffbea; border: 1px solid #ecc94b; font-size: 0.9rem;
  padding: 0.6rem 0.9rem 0.6rem 2rem; }
ul.notes li { margin: 0.25rem 0; }
"""

LANG_SWITCH = (
    '<div class="lang-switch" role="group" aria-label="Language">'
    '<button type="button" data-lang="en" aria-pressed="true">English</button>'
    '<button type="button" data-lang="th" aria-pressed="false">ภาษาไทย</button>'
    "</div>"
)

LANG_SCRIPT = """<script>
(function () {
  var root = document.documentElement;
  var buttons = document.querySelectorAll('.lang-switch button');
  function show(lang) {
    root.setAttribute('data-lang', lang);
    root.setAttribute('lang', lang);
    buttons.forEach(function (b) {
      b.setAttribute('aria-pressed', String(b.getAttribute('data-lang') === lang));
    });
    try { localStorage.setItem('ranking-page-lang', lang); } catch (e) {}
  }
  buttons.forEach(function (b) {
    b.addEventListener('click', function () { show(b.getAttribute('data-lang')); });
  });
  var saved = null;
  try { saved = localStorage.getItem('ranking-page-lang'); } catch (e) {}
  if (saved === 'en' || saved === 'th') { show(saved); }
})();
</script>"""

_BUCKET_TH = {
    "inappropriate": "ไม่เหมาะสม",
    "appropriate": "เหมาะสม",
    "unresolved": "ยังสรุปไม่ได้",
}
COMPONENT_TH = {"red_cell": "เม็ดเลือดแดง", "platelet": "เกล็ดเลือด"}


def bucket_th(bucket: str) -> str:
    return _BUCKET_TH.get(bucket, bucket)


YES = Bilingual("yes", "ใช่")
NO = Bilingual("no", "ไม่ใช่")
UNKNOWN_UNIT = Bilingual("unknown", "ไม่ทราบหน่วย")
NOTES_HEADING = Bilingual("How to read this page", "วิธีอ่านหน้านี้")
DOCTOR_NOTES_HEADING = Bilingual("How to read the doctor list", "วิธีอ่านรายชื่อแพทย์")
DOCTORS_HEADING = Bilingual("Ordering doctors", "แพทย์ผู้สั่งเลือด")


def of(part: int, whole: int) -> Bilingual:
    return Bilingual(f"{part} of {whole}", f"{part} จาก {whole}")


def top_doctors_heading(n: int) -> Bilingual:
    return Bilingual(f"Top {n} ordering doctors", f"แพทย์ผู้สั่งเลือด {n} อันดับแรก")


def top_departments_heading(n: int) -> Bilingual:
    return Bilingual(f"Top {n} departments", f"แผนก {n} อันดับแรก")


def page_notes(
    *,
    source: Bilingual,
    bucket: str,
    min_orders: int,
    has_doctor_list: bool,
    show_units: bool,
) -> tuple[Bilingual, ...]:
    """The notes above the tables. ``bucket`` and ``source`` are escaped."""
    b, bt = bucket, bucket_th(bucket)
    small = f"1 to {min_orders - 1}" if min_orders > 2 else "1"
    small_th = f"1 ถึง {min_orders - 1}" if min_orders > 2 else "1"
    ranked = (
        Bilingual(
            f"The department table is ranked by {b} rate. Only departments with "
            f"{min_orders} or more scored events get a rank by rate.",
            f"ตารางแผนกเรียงตามอัตรา{bt} แผนกต้องมี event ประเมินได้ตั้งแต่ "
            f"{min_orders} รายการขึ้นไปถึงจะได้อันดับตามอัตรา",
        )
        if has_doctor_list
        else Bilingual(
            f"Tables are ranked by {b} rate. Only groups with {min_orders} or more "
            "scored events get a rank by rate.",
            f"ตารางเรียงตามอัตรา{bt} กลุ่มต้องมี event ประเมินได้ตั้งแต่ "
            f"{min_orders} รายการขึ้นไปถึงจะได้อันดับตามอัตรา",
        )
    )
    omitted = ("Departments", "แผนก") if has_doctor_list else ("Groups", "กลุ่ม")
    notes = [
        Bilingual(f"Verdict source: {source.en}", f"ที่มาของผลประเมิน: {source.th}"),
        ranked,
        Bilingual(
            f"Groups with fewer than {min_orders} events come after the ranked rows. "
            "They are sorted by count and shown in grey, because a rate from "
            f"{small} events is not comparable.",
            f"กลุ่มที่มีไม่ถึง {min_orders} รายการอยู่ต่อท้ายแถวที่ได้อันดับ "
            f"เรียงตามจำนวนและแสดงเป็นสีเทา เพราะอัตราที่คิดจาก {small_th} "
            "รายการเอามาเทียบกันไม่ได้",
        ),
        Bilingual(
            f"{omitted[0]} with zero {b} events are not in the table. "
            "The totals below include them.",
            f"{omitted[1]}ที่ไม่มี event {bt}เลยจะไม่อยู่ในตาราง แต่ยอดรวมด้านล่างนับรวมไว้แล้ว",
        ),
        Bilingual(
            "Unresolved = needs review + insufficient evidence.",
            "ยังสรุปไม่ได้ = รอทบทวน + หลักฐานไม่พอ",
        ),
        Bilingual(
            "Mean Hb (g/dL) is the mean pre-transfusion haemoglobin of the group's "
            "scored red-cell events. Mean platelet (&times;10&sup3;/&micro;L) is the "
            "mean pre-transfusion platelet count of its scored platelet events. "
            "n is the number of events with a usable value. A dash (&mdash;) means "
            "that no event had a usable value. The range columns show the lowest "
            "and the highest value of the same events.",
            "Hb เฉลี่ย (g/dL) คือค่าเฉลี่ยฮีโมโกลบินก่อนให้เลือด จาก event "
            "เม็ดเลือดแดงที่ประเมินได้ของกลุ่มนั้น เกล็ดเลือดเฉลี่ย "
            "(&times;10&sup3;/&micro;L) คือค่าเฉลี่ยเกล็ดเลือดก่อนให้เลือด จาก event "
            "เกล็ดเลือดที่ประเมินได้ n คือจำนวน event ที่มีค่าใช้ได้ "
            "ถ้าไม่มีเลย ช่องนั้นจะแสดงเป็นขีด (&mdash;) คอลัมน์ช่วงแสดงค่าต่ำสุดและสูงสุด"
            "ของ event ชุดเดียวกัน",
        ),
        Bilingual(
            "Each event is credited to the doctor of its linked order.",
            "แต่ละ event นับให้แพทย์เจ้าของใบสั่งที่ผูกกับ event นั้น",
        ),
        Bilingual(
            "The 95% range is the Wilson interval of the rate. It shows the "
            "uncertainty of that rate. It is not a test of the difference between "
            "two groups. It treats events as independent, but several events from "
            "one patient are linked. Thus the true range is wider.",
            "ช่วง 95% คือช่วง Wilson ของอัตรา บอกว่าอัตรานั้นไม่แน่นอนแค่ไหน "
            "แต่ไม่ใช่การทดสอบว่าสองกลุ่มต่างกันจริงหรือไม่ ช่วงนี้คิดเหมือนทุก event "
            "เป็นอิสระต่อกัน ทั้งที่ event หลายรายการของผู้ป่วยคนเดียวกันเกี่ยวข้องกัน "
            "ช่วงจริงจึงกว้างกว่านี้",
        ),
    ]
    if show_units:
        notes.append(
            Bilingual(
                f"Requesting units shows the unit with the most {b} events of the "
                "department (BDVST.BDRFRLCT of the linked order). Then it shows how "
                "many events came from other units.",
                f"คอลัมน์หน่วยที่ขอเลือดแสดงหน่วยที่มี event {bt}มากที่สุดของแผนกนั้น "
                "(BDVST.BDRFRLCT ของใบสั่งที่ผูกไว้) ตามด้วยจำนวน event "
                "ที่มาจากหน่วยอื่น",
            )
        )
    notes.append(
        Bilingual(
            "ICU and ward events use the same criteria. Events exempt as "
            "peri-operative are not in N.",
            "event ใน ICU กับหอผู้ป่วยประเมินด้วยเกณฑ์เดียวกัน ส่วน event ช่วงผ่าตัดที่ได้รับยกเว้นไม่นับใน N",
        )
    )
    return tuple(notes)


def totals_line(
    *,
    total: int,
    appropriate: int,
    inappropriate: int,
    unresolved: int,
    returned: int | None,
    periop: int | None,
) -> Bilingual:
    """``returned`` / ``periop`` are ``None`` when the returns ledger is off."""
    extra_en = extra_th = ""
    if returned is not None and periop is not None:
        extra_en = (
            f"; {returned} returned/not-transfused excluded"
            f"; {periop} peri-op-exempt excluded"
        )
        extra_th = (
            f" ไม่นับเลือดที่ส่งคืนโดยไม่ได้ให้ {returned} รายการ "
            f"และ event ช่วงผ่าตัดที่ได้รับยกเว้น {periop} รายการ"
        )
    return Bilingual(
        f"Totals: {total} scored events: {appropriate} appropriate, "
        f"{inappropriate} inappropriate, {unresolved} unresolved{extra_en}.",
        f"ยอดรวม: event ที่ประเมินได้ {total} รายการ เหมาะสม {appropriate} "
        f"ไม่เหมาะสม {inappropriate} ยังสรุปไม่ได้ {unresolved}{extra_th}",
    )


def group_headers(
    bucket: str, min_orders: int, *, returns: bool, show_units: bool
) -> tuple[tuple[Bilingual | str, bool], ...]:
    """Ranking-table headers as (text, numeric) pairs, in column order."""
    b, bt = bucket, bucket_th(bucket)
    cols: list[tuple[Bilingual | str, bool]] = [
        (Bilingual("Rank", "อันดับ"), False),
        (Bilingual("Code", "รหัส"), False),
        (Bilingual("Name", "ชื่อ"), False),
        (Bilingual("Events (N)", "Event (N)"), True),
        (Bilingual("Appropriate", "เหมาะสม"), True),
        (Bilingual("Inappropriate", "ไม่เหมาะสม"), True),
        (Bilingual("Unresolved", "ยังสรุปไม่ได้"), True),
    ]
    if returns:
        cols += [
            (Bilingual("Returned, not transfused", "ส่งคืนโดยไม่ได้ให้"), True),
            (Bilingual("Peri-op transfusion (exempt)", "ให้ช่วงผ่าตัด (ยกเว้น)"), True),
        ]
    cols += [
        (Bilingual(f"{b} rate", f"อัตรา{bt}"), True),
        (Bilingual("95% range", "ช่วง 95%"), True),
    ]
    if show_units:
        cols.append(
            (
                Bilingual(
                    f"Requesting units ({b} events)", f"หน่วยที่ขอเลือด (event {bt})"
                ),
                False,
            )
        )
    cols += [
        (f"N &ge; {min_orders}", False),
        (Bilingual("Mean Hb (g/dL)", "Hb เฉลี่ย (g/dL)"), True),
        (Bilingual("Hb range (g/dL)", "ช่วง Hb (g/dL)"), True),
        (
            Bilingual(
                "Mean platelet (&times;10&sup3;/&micro;L)",
                "เกล็ดเลือดเฉลี่ย (&times;10&sup3;/&micro;L)",
            ),
            True,
        ),
        (
            Bilingual(
                "Platelet range (&times;10&sup3;/&micro;L)",
                "ช่วงเกล็ดเลือด (&times;10&sup3;/&micro;L)",
            ),
            True,
        ),
    ]
    return tuple(cols)


def units_cell(
    name: Bilingual | str, top: int, other_events: int, other_units: int
) -> Bilingual:
    """Requesting-units cell; ``name`` is escaped."""
    en, th = (name.en, name.th) if isinstance(name, Bilingual) else (name, name)
    if other_units == 0:
        return Bilingual(f"{en} {top} (all)", f"{th} {top} รายการ (ทั้งหมด)")
    plural = "unit" if other_units == 1 else "units"
    return Bilingual(
        f"{en} {top}; {other_events} from {other_units} other {plural}",
        f"{th} {top} รายการ อีก {other_events} รายการจากหน่วยอื่น {other_units} หน่วย",
    )


DOCTOR_LIST_HEADERS: tuple[tuple[Bilingual, bool], ...] = (
    (Bilingual("Code", "รหัส"), False),
    (Bilingual("Name", "ชื่อ"), False),
    (Bilingual("Role", "ตำแหน่ง"), False),
    (Bilingual("Department", "แผนก"), False),
    (Bilingual("Main unit (events)", "หน่วยหลัก (event)"), False),
    (Bilingual("Events", "Event"), True),
    (Bilingual("Inappropriate", "ไม่เหมาะสม"), True),
    (Bilingual("Rate (95% range)", "อัตรา (ช่วง 95%)"), True),
    (Bilingual("Expected", "ค่าคาดหมาย"), True),
    (Bilingual("Excess", "ส่วนเกิน"), True),
    (Bilingual("Above expected", "สูงกว่าคาด"), False),
    (
        Bilingual(
            "Later units on their order (inappropriate of scored)",
            "เลือดที่จ่ายต่อจากใบสั่งของแพทย์ (ไม่เหมาะสม จากที่ประเมินได้)",
        ),
        True,
    ),
    (Bilingual("Owner-confirmed", "ผู้ทบทวนยืนยัน"), False),
    (
        Bilingual("Mean pre-transfusion value (n; range)", "ค่าเฉลี่ยก่อนให้เลือด (n; ช่วง)"),
        False,
    ),
)

NO_COMPARISON = Bilingual(
    "&mdash; (no other doctor to compare with)", "&mdash; (ไม่มีแพทย์คนอื่นให้เทียบ)"
)
LABELS_NOT_SUPPLIED = Bilingual("labels not supplied", "ไม่ได้ใส่ไฟล์ label")
NONE_LABELLED = Bilingual("none labelled", "ยังไม่มี label")


def expected_with_fallback(expected: str, events: int) -> Bilingual:
    return Bilingual(
        f"{expected} ({events} vs other doctors in this audit: "
        "unit unknown or no other doctor in it)",
        f"{expected} ({events} รายการเทียบกับแพทย์คนอื่นใน audit นี้ "
        "เพราะไม่ทราบหน่วย หรือไม่มีแพทย์คนอื่นในหน่วยนั้น)",
    )


DOCTOR_LIST_NOTES: tuple[Bilingual, ...] = (
    Bilingual(
        "The list shows every doctor with a scored event. It is sorted by excess "
        "inappropriate events (inappropriate minus expected). It does not give "
        "rank numbers.",
        "รายชื่อนี้มีแพทย์ทุกคนที่มี event ประเมินได้ เรียงตามส่วนเกินของ event "
        "ไม่เหมาะสม (ไม่เหมาะสมลบด้วยค่าคาดหมาย) และไม่มีเลขอันดับ",
    ),
    Bilingual(
        "The doctor is the person who entered the linked order (BDVST.DCTREQ). "
        "The data does not show the decision of a supervising doctor.",
        "แพทย์ในรายชื่อคือคนที่บันทึกใบสั่งที่ผูกกับ event (BDVST.DCTREQ) "
        "ข้อมูลไม่ได้บอกว่าแพทย์ผู้ควบคุมตัดสินใจอย่างไร",
    ),
    Bilingual(
        "Events, Inappropriate and the rate count only the orders that the doctor "
        "placed: the doctor's own order, or a new order between two issues.",
        "คอลัมน์ 'Event' 'ไม่เหมาะสม' และ 'อัตรา' นับเฉพาะใบสั่งที่แพทย์คนนั้นสั่งเอง "
        "คือใบสั่งของตัวเอง หรือใบสั่งใหม่ที่สั่งระหว่างการจ่ายเลือดสองครั้ง",
    ),
    Bilingual(
        "Sometimes the blood bank issues a later unit against the doctor's older "
        "order. The doctor on duty can make that decision. Thus the list shows "
        "these units in a separate column and does not include them in the rate. "
        "The department table counts them.",
        "บางครั้งธนาคารเลือดจ่ายเลือดถุงถัดไปจากใบสั่งเก่าของแพทย์ "
        "และแพทย์เวรอาจเป็นคนตัดสินใจเอง รายชื่อจึงแยกถุงเหล่านี้ไว้อีกคอลัมน์ "
        "ไม่นับรวมในอัตรา แต่ตารางแผนกยังนับอยู่",
    ),
    Bilingual(
        "Expected is the number of inappropriate events that the doctor would have "
        "at the rate of the other doctors who ordered from the same requesting "
        "units. The comparison does not include the doctor.",
        "ค่าคาดหมายบอกว่า ถ้าแพทย์คนนั้นสั่งเลือดในอัตราเดียวกับแพทย์คนอื่น"
        "ที่สั่งจากหน่วยเดียวกัน จะมี event ไม่เหมาะสมกี่รายการ "
        "การเทียบนี้ไม่นับตัวแพทย์คนนั้นเอง",
    ),
    Bilingual(
        "If the unit is unknown, or no other doctor ordered from it, the comparison "
        "uses the rate of all other doctors in this audit (only the events in this "
        "report, not the whole hospital). The Expected cell shows how many events "
        "this applies to.",
        "ถ้าไม่ทราบว่าเป็นหน่วยไหน หรือไม่มีแพทย์คนอื่นสั่งจากหน่วยนั้น "
        "การเทียบจะใช้อัตราของแพทย์คนอื่นทั้งหมดใน audit นี้ (เฉพาะ event "
        "ในรายงานนี้ ไม่ใช่ทั้งโรงพยาบาล) ช่องค่าคาดหมายจะบอกว่าใช้วิธีนี้กับกี่ event",
    ),
    Bilingual(
        "Orders with no recorded doctor are in the list only for the totals. They "
        "are not peers of any doctor, because they can be the doctor's own orders. "
        "If there is no one to compare with, Expected and Excess are empty.",
        "ใบสั่งที่ไม่ได้บันทึกชื่อแพทย์ มีอยู่ในรายชื่อเพื่อให้ยอดรวมครบเท่านั้น "
        "และไม่นับเป็นกลุ่มเทียบของแพทย์คนไหน เพราะอาจเป็นใบสั่งของแพทย์คนนั้นเอง "
        "ถ้าไม่มีใครให้เทียบ ช่องค่าคาดหมายและส่วนเกินจะว่าง",
    ),
    Bilingual(
        "The list marks a doctor 'above expected' only when the doctor has "
        f"{MIN_EVENTS_TO_FLAG} or more events and the low end of the 95% range is "
        "higher than the expected rate.",
        f"แพทย์จะได้เครื่องหมาย 'สูงกว่าคาด' เมื่อมีตั้งแต่ {MIN_EVENTS_TO_FLAG} รายการ"
        "ขึ้นไป และอัตราแม้คิดที่ขอบล่างของช่วง 95% ก็ยังสูงกว่าอัตราคาดหมาย",
    ),
    Bilingual(
        "The 95% range treats events as independent, but several events from one "
        "patient are linked. Thus the true range is wider.",
        "ช่วง 95% คิดเหมือนทุก event เป็นอิสระต่อกัน ทั้งที่ event "
        "หลายรายการของผู้ป่วยคนเดียวกันเกี่ยวข้องกัน ช่วงจริงจึงกว้างกว่านี้",
    ),
    Bilingual(
        "Owner-confirmed shows, of the doctor's inappropriate events with a "
        "clinician label, how many the clinician also judged inappropriate. Labels "
        "on other events are not counted here.",
        "ช่อง 'ผู้ทบทวนยืนยัน' บอกว่า ในบรรดา event ไม่เหมาะสมของแพทย์ที่ผู้ทบทวน"
        "ติด label ไว้ มีกี่รายการที่ผู้ทบทวนเห็นว่าไม่เหมาะสมเหมือนกัน "
        "label ของ event อื่นไม่นับในช่องนี้",
    ),
    Bilingual(
        "'Labels not supplied' means that the run had no owner label file. 'None "
        "labelled' means that the file has no label for the doctor's inappropriate "
        "events.",
        "'ไม่ได้ใส่ไฟล์ label' หมายถึงรอบนี้ไม่มีไฟล์ label ของผู้ทบทวน "
        "ส่วน 'ยังไม่มี label' หมายถึงในไฟล์ไม่มี label ของ event "
        "ไม่เหมาะสมของแพทย์คนนี้เลย",
    ),
)


def notes_list(heading: Bilingual, notes: tuple[Bilingual, ...]) -> str:
    items = "".join(f"<li>{bi(n)}</li>" for n in notes)
    return f'<h3>{bi(heading)}</h3>\n<ul class="notes">{items}</ul>'
