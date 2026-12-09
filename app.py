import streamlit as st
import pandas as pd
import random
import time
import os
import json
from datetime import datetime
from urllib.parse import urlparse
import requests
from streamlit_js_eval import streamlit_js_eval
from questions_data import UP_CURRICULUM, SJT_QUESTIONS, MINI_TESTS, SPATIAL_CUBE_SVG

# ---------------- ตั้งค่าหน้าเว็บ ----------------
st.set_page_config(
    page_title="แบบสอบถามงานวิจัยแนะนำคณะและสาขาวิชา ม.พะเยา",
    page_icon="🎓",
    layout="centered"
)

AUTOSAVE_KEY = "project70_survey_autosave_v1"
PROFILE_WIDGET_KEYS = (
    "profile_faculty",
    "profile_major",
    "profile_custom_major",
    "profile_year",
    "profile_hs_program",
    "profile_gpax_hs",
    "profile_gpax_uni",
    "profile_satisfaction",
)
AUTOSAVE_WIDGET_KEYS = PROFILE_WIDGET_KEYS + tuple(
    [f"sjt_multi_q_{question['id']}" for question in SJT_QUESTIONS]
    + [f"mini_radio_{question['id']}" for question in MINI_TESTS]
)


def create_shuffled_sjt():
    shuffled = []
    for question in SJT_QUESTIONS:
        options = question["options"].copy()
        random.shuffle(options)
        shuffled.append({
            "id": question["id"],
            "question": question["question"],
            "options": options,
        })
    return shuffled


def clear_selected_major():
    st.session_state["profile_major"] = None
    st.session_state["profile_custom_major"] = ""


def is_valid_autosave(data):
    if not isinstance(data, dict) or type(data.get("version")) is not int or data["version"] != 1:
        return False
    if type(data.get("step")) is not int or data["step"] not in range(5):
        return False
    if not isinstance(data.get("metadata"), dict):
        return False
    if not isinstance(data.get("shuffled_sjt"), list) or len(data["shuffled_sjt"]) != len(SJT_QUESTIONS):
        return False
    valid_dimensions = {"Logic", "Language", "Spatial", "Systematic", "Interpersonal"}
    expected_question_ids = {question["id"] for question in SJT_QUESTIONS}
    restored_question_ids = set()
    for question in data["shuffled_sjt"]:
        if not isinstance(question, dict) or type(question.get("id")) is not int:
            return False
        if question["id"] not in expected_question_ids or question["id"] in restored_question_ids:
            return False
        restored_question_ids.add(question["id"])
        if not isinstance(question.get("question"), str):
            return False
        options = question.get("options")
        if not isinstance(options, list) or len(options) != 5:
            return False
        if any(
            not isinstance(option, list)
            or len(option) != 2
            or not isinstance(option[0], str)
            or option[1] not in valid_dimensions
            for option in options
        ):
            return False
        if len({option[0] for option in options}) != len(options):
            return False
    if restored_question_ids != expected_question_ids:
        return False
    if not isinstance(data.get("sjt_answers"), dict):
        return False
    if type(data.get("mini_idx")) is not int or not 0 <= data["mini_idx"] < len(MINI_TESTS):
        return False
    if not isinstance(data.get("mini_results"), dict):
        return False
    if not isinstance(data.get("widget_state", {}), dict):
        return False
    mini_start_time = data.get("mini_start_time")
    if mini_start_time is not None and type(mini_start_time) not in (int, float):
        return False
    for question_id, dimensions in data["sjt_answers"].items():
        try:
            question_id = int(question_id)
        except (TypeError, ValueError):
            return False
        if not 1 <= question_id <= len(SJT_QUESTIONS):
            return False
        if not isinstance(dimensions, list) or not all(dimension in valid_dimensions for dimension in dimensions):
            return False
    return True


def local_storage_read_expression():
    storage_key = json.dumps(AUTOSAVE_KEY)
    return (
        "(() => { try { "
        f"return JSON.stringify({{ok: true, value: localStorage.getItem({storage_key})}}); "
        "} catch (error) { "
        "return JSON.stringify({ok: false, error: String(error)}); "
        "} })()"
    )


def local_storage_write_expression(value):
    storage_key = json.dumps(AUTOSAVE_KEY)
    storage_value = json.dumps(value)
    return (
        "(() => { try { "
        f"localStorage.setItem({storage_key}, {storage_value}); "
        "return JSON.stringify({ok: true}); "
        "} catch (error) { "
        "return JSON.stringify({ok: false, error: String(error)}); "
        "} })()"
    )


def local_storage_clear_expression():
    storage_key = json.dumps(AUTOSAVE_KEY)
    return (
        "(() => { try { "
        f"localStorage.removeItem({storage_key}); "
        "return JSON.stringify({ok: true}); "
        "} catch (error) { "
        "return JSON.stringify({ok: false, error: String(error)}); "
        "} })()"
    )


def autosave_payload():
    return {
        "version": 1,
        "step": st.session_state.step,
        "metadata": st.session_state.metadata,
        "shuffled_sjt": st.session_state.shuffled_sjt,
        "sjt_answers": st.session_state.sjt_answers,
        "mini_idx": st.session_state.mini_idx,
        "mini_start_time": st.session_state.mini_start_time,
        "mini_results": st.session_state.mini_results,
        "widget_state": {
            key: st.session_state[key]
            for key in AUTOSAVE_WIDGET_KEYS
            if key in st.session_state
        },
    }


# ---------------- ระบบเชื่อมต่อฐานข้อมูล Google Sheets ----------------
def save_to_google_sheets(row_dict):
    """ส่งข้อมูล 1 แถวไปยัง Apps Script webhook ของ Google Sheets"""
    if "gsheet_webhook_url" not in st.secrets:
        return False, "โหมดบันทึกสำรองในเครื่อง (ยังไม่ได้ตั้งค่า Streamlit secret: gsheet_webhook_url)"

    webhook_url = st.secrets["gsheet_webhook_url"]
    parsed_url = urlparse(webhook_url.strip()) if isinstance(webhook_url, str) else None
    if parsed_url is None or parsed_url.scheme != "https" or not parsed_url.netloc:
        return False, "ค่า Streamlit secret 'gsheet_webhook_url' ต้องเป็น URL แบบ HTTPS"

    try:
        response = requests.post(
            webhook_url.strip(),
            data={"payload": json.dumps(row_dict, ensure_ascii=False)},
            timeout=15,
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        error_response = getattr(exc, "response", None)
        status_code = error_response.status_code if error_response is not None else None
        if status_code is not None:
            return False, f"ส่งข้อมูลไปยัง Google Sheets webhook ไม่สำเร็จ (HTTP {status_code})"
        return False, f"ส่งข้อมูลไปยัง Google Sheets webhook ไม่สำเร็จ ({type(exc).__name__})"

    return True, "ส่งข้อมูลไปยัง Google Sheets เรียบร้อยแล้ว"

def save_local_backup(row_dict):
    """บันทึกสำรองลงไฟล์ CSV ในเครื่องเผื่อกรณีทดสอบบน Local"""
    file_path = "survey_responses_backup.csv"
    df_new = pd.DataFrame([row_dict])
    if os.path.exists(file_path):
        df_new.to_csv(file_path, mode="a", header=False, index=False, encoding="utf-8-sig")
    else:
        df_new.to_csv(file_path, mode="w", header=True, index=False, encoding="utf-8-sig")

# ---------------- ตั้งค่า Session State ----------------
if "_autosave_loaded" not in st.session_state:
    storage_read_result = streamlit_js_eval(
        js_expressions=local_storage_read_expression(),
        key="survey_autosave_load",
    )
    if storage_read_result is None:
        st.stop()

    autosave_warning = None
    try:
        storage_status = json.loads(storage_read_result)
        if not isinstance(storage_status, dict) or not storage_status.get("ok"):
            error = storage_status.get("error", "ไม่สามารถเข้าถึง localStorage ได้") if isinstance(storage_status, dict) else "ข้อมูลสถานะ localStorage ไม่ถูกต้อง"
            autosave_warning = f"ไม่สามารถโหลดข้อมูลอัตโนมัติจากเบราว์เซอร์ได้: {error}"
        elif storage_status.get("value") is not None:
            saved_data = json.loads(storage_status["value"])
            if not is_valid_autosave(saved_data):
                autosave_warning = "ข้อมูลบันทึกอัตโนมัติไม่ถูกต้อง จึงเริ่มแบบสอบถามใหม่"
            else:
                st.session_state["step"] = saved_data["step"]
                st.session_state["metadata"] = saved_data["metadata"]
                st.session_state["shuffled_sjt"] = saved_data["shuffled_sjt"]
                st.session_state["sjt_answers"] = {
                    int(question_id): dimensions
                    for question_id, dimensions in saved_data["sjt_answers"].items()
                }
                st.session_state["mini_idx"] = saved_data["mini_idx"]
                st.session_state["mini_start_time"] = saved_data.get("mini_start_time")
                st.session_state["mini_results"] = saved_data["mini_results"]
                for key, value in saved_data.get("widget_state", {}).items():
                    if key not in AUTOSAVE_WIDGET_KEYS:
                        continue
                    if key.startswith("sjt_multi_q_"):
                        if isinstance(value, list) and all(isinstance(item, str) for item in value):
                            st.session_state[key] = value
                    elif value is None or isinstance(value, str):
                        st.session_state[key] = value
    except (json.JSONDecodeError, TypeError):
        autosave_warning = "ข้อมูลบันทึกอัตโนมัติอ่านไม่ได้ จึงเริ่มแบบสอบถามใหม่"

    st.session_state["_autosave_warning"] = autosave_warning
    st.session_state["_autosave_loaded"] = True

if "step" not in st.session_state:
    st.session_state.step = 0  # 0: PDPA, 1: ข้อมูลพื้นฐาน, 2: SJT 1-10, 3: Mini-Test 11-15, 4: เสร็จสิ้น
if "metadata" not in st.session_state:
    st.session_state.metadata = {}
if "shuffled_sjt" not in st.session_state:
    st.session_state.shuffled_sjt = create_shuffled_sjt()
if "sjt_answers" not in st.session_state:
    st.session_state.sjt_answers = {}
if "mini_idx" not in st.session_state:
    st.session_state.mini_idx = 0
if "mini_start_time" not in st.session_state:
    st.session_state.mini_start_time = None
if "mini_results" not in st.session_state:
    st.session_state.mini_results = {}

# ---------------- ส่วนหัวของเว็บแอปพลิเคชัน ----------------
st.title("🎓 แบบสอบถามเพื่อการวิจัย")
st.caption("การพัฒนาแอปพลิเคชันแนะนำคณะและสาขาวิชาด้วยการเรียนรู้ของเครื่อง สำหรับนักเรียนชั้นมัธยมศึกษาปีที่ 6 (กรณีศึกษามหาวิทยาลัยพะเยา)")
st.caption("ระบบบันทึกความคืบหน้าไว้ในเบราว์เซอร์นี้อัตโนมัติ และลบข้อมูลเมื่อส่งแบบสอบถามหรือเริ่มใหม่")
if st.session_state.get("_autosave_warning"):
    st.warning(st.session_state["_autosave_warning"])

# แถบแสดงความคืบหน้า
progress_map = {0: 0.05, 1: 0.25, 2: 0.55, 3: 0.80, 4: 1.0}
st.progress(progress_map[st.session_state.step])

# ==========================================================
# STEP 0: คำชี้แจงและจริยธรรมการวิจัย (Informed Consent)
# ==========================================================
if st.session_state.step == 0:
    st.subheader("คำชี้แจงและจริยธรรมการวิจัย (Informed Consent)")
    st.info("""
    แบบสอบถามนี้เป็นส่วนหนึ่งของการวิจัยในรายวิชา 231396 หัวข้อปัจจุบันทางวิทยาการข้อมูลและการประยุกต์ 
    และรายวิชา 231391 ระเบียบวิธีการวิจัย สาขาวิชาวิทยาการข้อมูลและการประยุกต์ 
    คณะเทคโนโลยีสารสนเทศและการสื่อสาร มหาวิทยาลัยพะเยา

    * **กลุ่มเป้าหมาย:** นิสิตระดับปริญญาตรี ชั้นปีที่ 2–4 มหาวิทยาลัยพะเยา
    * **ระยะเวลาในการทำ:** ประมาณ 2.5 – 3 นาที (จำนวน 15 ข้อคำถามหลัก)
    * **การรักษาความลับ:** ข้อมูลทั้งหมดจะถูกเก็บเป็นความลับ ไม่มีการเก็บชื่อ-นามสกุล หรือรหัสนิสิตที่สามารถระบุตัวตนได้ และจะนำไปวิเคราะห์ในภาพรวมทางวิชาการเท่านั้น
    """)
    consent = st.checkbox("ข้าพเจ้ายินยอมเข้าร่วมตอบแบบสอบถามนี้ด้วยความสมัครใจ")
    if st.button("เริ่มทำแบบสอบถาม ➡️", type="primary", disabled=not consent):
        st.session_state.step = 1
        st.rerun()

# ==========================================================
# STEP 1: ข้อมูลพื้นฐานและการคัดกรอง (8 ข้อ)
# ==========================================================
elif st.session_state.step == 1:
    st.subheader("ส่วนที่ 1: ข้อมูลพื้นฐานและการคัดกรอง")
    st.caption("ข้อมูลส่วนนี้ใช้สำหรับคัดกรองกลุ่มตัวอย่างต้นแบบและวิเคราะห์เกณฑ์คุณสมบัติเบื้องต้นเท่านั้น")

    st.markdown("**1. คณะและสาขาวิชาที่กำลังศึกษาอยู่ (กรุณาติ๊กเลือกคณะทางซ้าย เพื่อเปิดช่องเลือกสาขาทางขวา)**")
    col_fac, col_maj = st.columns([1.25, 1])

    with col_fac:
        selected_faculty = st.radio(
            "เลือกคณะ / วิทยาลัย (18 คณะ)",
            options=list(UP_CURRICULUM.keys()),
            index=None,
            key="profile_faculty",
            on_change=clear_selected_major,
        )

    selected_major = None
    custom_major = ""
    faculty_group = ""

    with col_maj:
        if selected_faculty is not None:
            faculty_group = UP_CURRICULUM[selected_faculty]["group"]
            majors_list = UP_CURRICULUM[selected_faculty]["majors"]
            st.success(f"สังกัด: **{faculty_group}**")
            selected_major = st.selectbox(
                f"เลือกสาขาวิชาใน{selected_faculty}",
                options=majors_list,
                index=None,
                placeholder="-- กดเพื่อเลือกสาขาวิชา --",
                key="profile_major",
            )
            if selected_major == "อื่น ๆ (ระบุเอง)":
                custom_major = st.text_input(
                    "โปรดระบุชื่อสาขาวิชาของท่าน",
                    key="profile_custom_major",
                )
        else:
            st.caption("👈 กรุณาติ๊กเลือกคณะทางด้านซ้าย เพื่อเปิดช่องเลือกสาขาวิชา")

    st.divider()

    year = st.radio(
        "2. ชั้นปีที่กำลังศึกษาอยู่ปัจจุบัน (เฉพาะชั้นปีที่ 2–4)",
        options=["ชั้นปีที่ 2", "ชั้นปีที่ 3", "ชั้นปีที่ 4"],
        horizontal=True,
        index=None,
        key="profile_year",
    )

    hs_program = st.selectbox(
        "3. แผนการเรียนในระดับชั้นมัธยมศึกษาตอนปลาย (ม.6)",
        options=["วิทย์-คณิต", "ศิลป์-คำนวณ", "ศิลป์-ภาษา", "ศิลป์-สังคม / ทั่วไป", "ปวช. / กศน. / อื่น ๆ"],
        index=None,
        placeholder="-- เลือกแผนการเรียน --",
        key="profile_hs_program",
    )

    col_g1, col_g2 = st.columns(2)
    with col_g1:
        gpax_hs = st.selectbox(
            "4. เกรดเฉลี่ยสะสมตอนจบ ม.6 (GPAX ม.6)",
            options=["ต่ำกว่า 2.50", "2.50 – 2.74", "2.75 – 2.99", "3.00 – 3.49", "3.50 ขึ้นไป"],
            index=None,
            placeholder="-- เลือกช่วงเกรด ม.6 --",
            key="profile_gpax_hs",
        )
    with col_g2:
        gpax_uni = st.selectbox(
            "5. เกรดเฉลี่ยสะสมในมหาวิทยาลัยปัจจุบัน (GPAX)",
            options=["ต่ำกว่า 2.00", "2.00 – 2.49", "2.50 – 2.99", "3.00 – 3.49", "3.50 ขึ้นไป"],
            index=None,
            placeholder="-- เลือกช่วงเกรดมหาวิทยาลัย --",
            key="profile_gpax_uni",
        )

    satisfaction = st.radio(
        "6. ระดับความพึงพอใจและความรู้สึกว่า 'คณะและสาขาวิชานี้เหมาะสมกับตนเอง'",
        options=[
            "1 = ไม่เหมาะสมเลย (กำลังวางแผนซิ่วหรือย้ายคณะ)",
            "2 = ค่อนข้างไม่เหมาะสม (เรียนฝืนตัวเองมาก)",
            "3 = ปานกลาง (พอเรียนได้เรื่อย ๆ)",
            "4 = ค่อนข้างเหมาะสม (เรียนได้เข้าใจและมีความสุข)",
            "5 = เหมาะสมมากที่สุด (ตรงกับความถนัดและชอบมาก)"
        ],
        index=None,
        key="profile_satisfaction",
    )

    if st.button("ถัดไป: ส่วนที่ 2 แบบวัดพฤติกรรม ➡️", type="primary"):
        final_major = custom_major.strip() if selected_major == "อื่น ๆ (ระบุเอง)" else selected_major
        if not (selected_faculty and final_major and year and hs_program and gpax_hs and gpax_uni and satisfaction):
            st.error("⚠️ กรุณากรอกและเลือกข้อมูลให้ครบถ้วนทุกข้อก่อนไปขั้นตอนถัดไป")
        else:
            sat_score = int(satisfaction.split(" ")[0])
            is_valid_gt = (sat_score >= 4) and (gpax_uni in ["2.50 – 2.99", "3.00 – 3.49", "3.50 ขึ้นไป"])
            st.session_state.metadata = {
                "Faculty_Group": faculty_group,
                "Faculty": selected_faculty,
                "Major": final_major,
                "Year": year,
                "HS_Program": hs_program,
                "GPAX_HS": gpax_hs,
                "GPAX_Uni": gpax_uni,
                "Satisfaction": sat_score,
                "Is_Valid_Ground_Truth": is_valid_gt
            }
            st.session_state.step = 2
            st.rerun()

# ==========================================================
# STEP 2: แบบวัดพฤติกรรมเชิงสถานการณ์ (Micro-SJT: ข้อ 1–10)
# ==========================================================
elif st.session_state.step == 2:
    st.subheader("ส่วนที่ 2: แบบวัดพฤติกรรมเชิงสถานการณ์ (ข้อ 1–10)")
    st.caption("โปรดเลือกตัวเลือกที่ตรงกับพฤติกรรมของท่านได้มากกว่า 1 ข้อในแต่ละสถานการณ์ (ไม่มีคำตอบที่ถูกหรือผิด)")

    for item in st.session_state.shuffled_sjt:
        qid = item["id"]
        st.markdown(f"**{item['question']}**")
        option_texts = [opt[0] for opt in item["options"]]
        choices = st.multiselect(
            f"เลือกคำตอบข้อ {qid}",
            options=option_texts,
            placeholder="เลือกได้มากกว่า 1 ข้อ",
            key=f"sjt_multi_q_{qid}",
            label_visibility="collapsed"
        )
        selected_dims = [
            dim for text, dim in item["options"]
            if text in choices
        ]
        if selected_dims:
            st.session_state.sjt_answers[qid] = selected_dims
        else:
            st.session_state.sjt_answers.pop(qid, None)
        st.write("")

    col_back, col_next = st.columns([1, 2])
    with col_back:
        if st.button("⬅️ ย้อนกลับ"):
            st.session_state.step = 1
            st.rerun()
    with col_next:
        if st.button("ถัดไป: ส่วนที่ 3 มินิทดสอบความถนัดจับเวลา ➡️", type="primary"):
            if len(st.session_state.sjt_answers) < 10:
                st.error(f"⚠️ กรุณาเลือกอย่างน้อย 1 ตัวเลือกในทุกข้อ (ตอบแล้ว {len(st.session_state.sjt_answers)}/10 ข้อ)")
            else:
                st.session_state.step = 3
                st.session_state.mini_idx = 0
                st.session_state.mini_start_time = time.time()
                st.rerun()

# ==========================================================
# STEP 3: มินิทดสอบความถนัดแบบเกมสั้นจับเวลา (ข้อ 11–15)
# ==========================================================
elif st.session_state.step == 3:
    idx = st.session_state.mini_idx
    q_data = MINI_TESTS[idx]
    dim = q_data["dimension"]

    if st.session_state.mini_start_time is None:
        st.session_state.mini_start_time = time.time()

    st.subheader(f"ส่วนที่ 3: มินิทดสอบความถนัด ({idx + 1}/5)")
    st.info(f"⏱️ **เวลาแนะนำสำหรับข้อนี้: {q_data['recommended_sec']} วินาที** — ระบบจะบันทึกเวลาตอบสนอง (สูงสุดไม่เกิน 30 วินาที) หากไม่ถนัดหรือไม่มั่นใจ สามารถกดปุ่ม **'ข้าม (Skip)'** ได้ทันที")

    st.markdown(f"#### {q_data['title']}")
    if q_data["has_svg"]:
        st.markdown(SPATIAL_CUBE_SVG, unsafe_allow_html=True)
    st.markdown(q_data["prompt"])

    user_choice = st.radio(
        "เลือกคำตอบของท่าน:",
        options=q_data["options"],
        index=None,
        key=f"mini_radio_{q_data['id']}"
    )

    col_sub, col_skip = st.columns([2, 1])
    with col_sub:
        submit_clicked = st.button("ยืนยันคำตอบ ✅", type="primary", use_container_width=True)
    with col_skip:
        skip_clicked = st.button("ข้ามข้อนี้ (Skip) ⏭️", use_container_width=True)

    if submit_clicked or skip_clicked:
        if submit_clicked and user_choice is None:
            st.warning("⚠️ กรุณาเลือกคำตอบก่อนกดยืนยัน หรือกดปุ่ม 'ข้ามข้อนี้ (Skip)' หากไม่ต้องการตอบ")
        else:
            # คำนวณเวลาตอบสนอง (เพดานสูงสุด 30.0 วินาที)
            raw_rt = time.time() - st.session_state.mini_start_time
            capped_rt = min(round(raw_rt, 2), 30.0)

            if skip_clicked:
                is_correct = 0
                is_skipped = 1
            elif q_data.get("no_correct_answer", False):
                # กรณีไม่มีถูก-ผิด (ข้อ 15): บันทึกรหัสตัวเลือก 1, 2, 3, 4 แทน
                is_correct = q_data["options"].index(user_choice) + 1
                is_skipped = 0
            else:
                # กรณีข้อ 11-14: บันทึก 1 (ถูก) หรือ 0 (ผิด)
                is_correct = 1 if user_choice == q_data["correct_answer"] else 0
                is_skipped = 0

            st.session_state.mini_results[f"Test_{dim}"] = is_correct
            st.session_state.mini_results[f"RT_{dim}"] = capped_rt
            st.session_state.mini_results[f"Skip_{dim}"] = is_skipped

            # ไปข้อถัดไป หรือ บันทึกข้อมูลเมื่อครบ 5 ข้อ
            if idx + 1 < len(MINI_TESTS):
                st.session_state.mini_idx += 1
                st.session_state.mini_start_time = time.time()
                st.rerun()
            else:
                # คำนวณสัดส่วนคะแนน SJT ทั้ง 5 มิติ
                dims = ["Logic", "Language", "Spatial", "Systematic", "Interpersonal"]
                sjt_counts = {d: 0 for d in dims}
                for ans_dims in st.session_state.sjt_answers.values():
                    for ans_dim in set(ans_dims):
                        sjt_counts[ans_dim] += 1
                sjt_features = {f"SJT_{d}": round(sjt_counts[d] / 10.0, 2) for d in dims}

                # รวมข้อมูลทั้งหมด 30 คอลัมน์
                final_row = {"Timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
                final_row.update(st.session_state.metadata)
                final_row.update(sjt_features)
                final_row.update(st.session_state.mini_results)

                with st.spinner("กำลังบันทึกข้อมูลคำตอบ..."):
                    save_local_backup(final_row)
                    gs_ok, gs_msg = save_to_google_sheets(final_row)
                    st.session_state.save_status = (gs_ok, gs_msg)

                st.session_state.step = 4
                st.rerun()

# ==========================================================
# STEP 4: หน้าขอบคุณเมื่อส่งแบบสอบถามสำเร็จ
# ==========================================================
elif st.session_state.step == 4:
    st.balloons()
    st.success("🎉 บันทึกข้อมูลแบบสอบถามเรียบร้อยแล้ว ขอบคุณนิสิตมหาวิทยาลัยพะเยาทุกท่านที่สละเวลาร่วมเป็นส่วนหนึ่งของงานวิจัยนี้ครับ!")
    
    gs_ok, gs_msg = st.session_state.get("save_status", (False, ""))
    if gs_msg:
        st.caption(f"สถานะระบบ: {gs_msg}")

    if st.button("ทำแบบสอบถามใหม่อีกครั้ง (สำหรับผู้ตอบคนถัดไป)"):
        for key in list(st.session_state.keys()):
            if key != "_autosave_loaded":
                del st.session_state[key]
        st.session_state["_autosave_loaded"] = True
        st.rerun()

if st.session_state.get("_autosave_loaded"):
    if st.session_state.step in (0, 4):
        autosave_expression = local_storage_clear_expression()
    else:
        serialized_state = json.dumps(
            autosave_payload(),
            ensure_ascii=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        autosave_expression = local_storage_write_expression(serialized_state)

    autosave_result = streamlit_js_eval(
        js_expressions=autosave_expression,
        key="survey_autosave_write",
    )
    if autosave_result is not None:
        try:
            autosave_status = json.loads(autosave_result)
        except (json.JSONDecodeError, TypeError):
            st.session_state["_autosave_warning"] = "ไม่สามารถยืนยันสถานะการบันทึกอัตโนมัติได้"
        else:
            if isinstance(autosave_status, dict) and autosave_status.get("ok"):
                st.session_state["_autosave_warning"] = None
            else:
                error = autosave_status.get("error", "ไม่ทราบสาเหตุ") if isinstance(autosave_status, dict) else "ข้อมูลสถานะไม่ถูกต้อง"
                st.session_state["_autosave_warning"] = f"ไม่สามารถบันทึกข้อมูลในเบราว์เซอร์ได้: {error}"

    if st.session_state.get("_autosave_warning"):
        st.warning(st.session_state["_autosave_warning"])