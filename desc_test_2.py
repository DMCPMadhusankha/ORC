import streamlit as st
import pandas as pd
import requests
from requests.auth import HTTPBasicAuth
from bs4 import BeautifulSoup
import json
import pdfplumber
import io
from openai import OpenAI

# --- Configuration ---
ORACLE_BASE_URL = "https://egmh-test.fa.us6.oraclecloud.com"
USERNAME = "REST_API_USER_TEST"
PASSWORD = "Welcome1"

client = OpenAI(api_key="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")

HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json"
}

ACTIVE_STATUSES = [
    "To Be Reviewed",
    "Selected For Screening",
    "Interview",
    "Selected for Second Interview",
    "Interview to Be Scheduled",
    "Interview Scheduled",
    "Interview Completed",
    "Feedback Requested",
    "To Be Created",
    "Draft",
    "Extended"
]

headers = {
        "REST-Framework-Version": "4",
        "Content-Type": "application/json"
    }

# ---------------------------
# COMMON API CALL
# ---------------------------

def apiCall(reqUrl):
    try:
        r = requests.get(reqUrl, auth=HTTPBasicAuth(USERNAME, PASSWORD), headers=headers)

        if r.status_code != 200:
            #st.error(f"Error {r.status_code}: {r.text}. Incorrect request")
            return None
        
        return r

    except Exception as e:
        st.error(f"Error: {e}")
        return None

# ---------------------------
# Requisition details
# ---------------------------

def getReqDetails(reqNumber):
    reqUrl = f"{ORACLE_BASE_URL}/hcmRestApi/resources/11.13.18.05/recruitingICEJobRequisitionDetails/{reqNumber}"

    return apiCall(reqUrl).json()

# ---------------------------
# Candidate details
# ---------------------------

def getCandidateDetails(reqNumber):
    candUrl = f"{ORACLE_BASE_URL}/hcmRestApi/resources/latest/recruitingJobApplications?q=RequisitionNumber={reqNumber}&limit=5000"

    dataSet = apiCall(candUrl).json()

    if not dataSet:
        return []
    
    candidates = dataSet.get("items", [])

    for c in candidates:
        appId = c.get("JobApplicationId")
        cvContent = ""
        fileName = "Resume.pdf"
        cvUrl = ""
        binaryData = ""

        if appId:
            attachURL = f"{ORACLE_BASE_URL}/hcmRestApi/resources/11.13.18.05/recruitingJobApplications/{appId}/child/attachments"

            try:
                attachData = apiCall(attachURL).json()
                
                if attachData and attachData.get("items"):
                    for a in attachData.get("items", []):
                        if a.get("CategoryName") == "IRC_CANDIDATE_RESUME":
                            fileName = a.get("FileName") or fileName
                            for l in a.get("links", []):
                                if l.get("rel") == "enclosure":
                                    response = apiCall(l.get("href"))

                                    if response and response.status_code == 200:
                                        cvUrl = l.get("href")
                                        binaryData = response.content

                                        with pdfplumber.open(io.BytesIO(response.content)) as pdf:
                                            text = ""

                                            for page in pdf.pages:
                                                text += page.extract_text() or ""

                                            cvContent = text
                            break
            
            except Exception as e:
                print("Attachment error:", str(e))
            
        c["Content"] = cvContent
        c["FileName"] = fileName
        c["url"] = cvUrl
        c["binaryData"] = binaryData

    return candidates

# ---------------------------
# PROCESS CANDIDATES
# ---------------------------

def processCandidates(candidateData):
    rows = []
    activeCount = 0

    for c in candidateData:
        name = c.get("CandidateName", "N/A")

        phase = c.get("PhaseName") or c.get("CurrentPhaseName") or "N/A"
        state = c.get("StateName") or c.get("CurrentStateName") or "N/A"

        if state and state.lower() in [s.lower() for s in ACTIVE_STATUSES]:
            activeCount += 1

        rows.append({
            "Name": name,
            "Phase": phase,
            "Status": state,
            "Content": c.get("Content", ""),
            "FileName": c.get("FileName", "Resume.pdf"),
            "url": c.get("url"),
            "binaryData": c.get("binaryData")
        })

    #df = pd.DataFrame(rows)
    return rows, activeCount 

# ---------------------------
# READ PDF
# ---------------------------

def ATSScore(jobD, candidates):
    for i in candidates:
        analysis = getATSAnalysis(jobD, i["Content"])
        
        if analysis:
            i["score"] = analysis["score"]
            i["breakdown"] = analysis["breakdown"]
            i["strengths"] = analysis["strengths"]
            i["weaknesses"] = analysis["weaknesses"]
            i["final_verdict"] = analysis["final_verdict"]
            i["summary"] = analysis["summary"]
        else:
            i["score"] = ""
            i["breakdown"] = ""
            i["strengths"] = ""
            i["weaknesses"] = ""
            i["final_verdict"] = ""
            i["summary"] = ""

# ---------------------------
# OPEN AI CONNECT
# ---------------------------

def getATSAnalysis(jobD, canCV):
    prompt = f"""
        Hi, I would like to find the ATS score out of 100, for a given CV according to the JD. 
        CV needs to be evaluated under 3 main categories, Skills, Experience and Education. 
        Point allocation for mentioned areas as follow 
        Skills 30 points
        Experience 45 points
        Education 25 points
        Once you evaluate the CV, I need you help on generating a valid JSON file according to below format. Furthermore, since the CV content and the JD will be extracted from another system, you may have few HTML tags within the content which needs to be excluded during the evaluation.
        Last but not least, please return ONLY valid JSON. No explanation. No markdown.
        {{
        "score": Aggregate of Skill, Experience and Education. should be a number,
        "breakdown": {{
            "skills_match": number,
            "experience_match": number,
            "education_match": number
        }},
        "strengths": [],
        "weaknesses": [],
        "final_verdict": "PROCEED or REJECT",
        "summary": ""
        }}

        JOB DESCRIPTION:
        {jobD}

        CV:
        {canCV}
        """
    try:
        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": prompt}],
            temperature=0
        )

        content = response.choices[0].message.content.strip()

        if content.startswith("```"):
            content = content.replace("```json", "").replace("```", "").strip()

        result = json.loads(content)

        return result

    except Exception as e:
        print("❌ ERROR:", str(e))
        print("⚠️ RAW RESPONSE:", content if 'content' in locals() else "No response")
        return None

# ---------------------------
# CV DOWNLOAD
# ---------------------------

@st.fragment
def downloadButton(info):
    st.download_button(
        label="📄 View CV",
        data=info["binaryData"],
        file_name=info["FileName"],
        key=f"dl_{info['url']}"
    )

# ---------------------------
# UI
# ---------------------------

st.set_page_config(layout="wide")

st.title("📊 Oracle Recruiting Dashboard")
reqNumber = st.text_input("Enter Requisition Number")

if st.button("Search"):
    if not reqNumber:
        st.warning("Enter a requisition number")
        st.stop()

    reqDetails = []
    candidateDetails = []
    df = []
    activeCount = 0

    with st.spinner("Fetching data..."):
        reqDetails = getReqDetails(reqNumber)
        JobDesc = reqDetails['InternalDescriptionStr'] or reqDetails['ExternalDescriptionStr']
        
        candidateDetails = getCandidateDetails(reqNumber)
        df, activeCount = processCandidates(candidateDetails)

        st.header(f"📌 {reqDetails['Title']}")

        col1, col2 = st.columns(2)
        
        col1.metric("Total applicants",len(candidateDetails))
        col2.metric("Active applicants", activeCount)

        ATSScore(JobDesc, df)

        st.header("👥 Candidates")
        st.divider()
        
        for c in df:
            strengthData = ""
            weeknessData = ""

            col1, col2 = st.columns([4, 1])
                
            with col1:
                st.subheader(f"👤 {c['Name']}")
                if c["url"]:
                    downloadButton(c)
                else:
                    st.write("No CV attached by the candidate")

                col3, col4, col5 = st.columns([1, 2, 2])
                with col3:
                    st.markdown('<p style="font-size:18px; font-weight: bold;">Breakdown</p>', unsafe_allow_html=True)
                    
                    i = c.get("breakdown", {})
                    st.markdown(
                        f"- Skills match : {i.get('skills_match')}\n"
                        f"- Experience Match : {i.get('experience_match')}\n"
                        f"- Education Match : {i.get('education_match')}"
                    )

                with col4:
                    st.markdown('<p style="font-size:18px; font-weight: bold;">Strengths</p>', unsafe_allow_html=True)

                    for j in c.get("strengths", []):
                        strengthData += f"- {j}\n"
                    st.markdown(strengthData)

                with col5:
                    st.markdown('<p style="font-size:18px; font-weight: bold;">Weaknesses</p>', unsafe_allow_html=True)

                    for k in c.get("weaknesses", []):
                        weeknessData += f"- {k}\n"
                    st.markdown(weeknessData)
                    
                
            with col2:
                if c["final_verdict"] == "PROCEED":
                    st.success("✅ Proceed")
                else:
                    st.error("❌ Reject")
                st.markdown(f'<p style="font-size:80px; font-weight: bold; text-align: center;">{c["score"]}%</p>', unsafe_allow_html=True)

            st.markdown('<p style="font-size:18px; font-weight: bold;">Summary</p>', unsafe_allow_html=True)
            st.write(c["summary"])
            
            st.divider()