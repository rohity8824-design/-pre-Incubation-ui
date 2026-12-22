import os
import json
import re
import sqlite3
import smtplib
import shutil
import zipfile
from functools import wraps
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime
from flask import Flask, request, jsonify, send_from_directory, session
from flask_cors import CORS
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)

# ======================================
# SESSION & CORS CONFIGURATION (UPDATED)
# ======================================
app.secret_key = os.environ.get('SECRET_KEY', 'change-this-to-a-random-secret-string-later')

# Cookies aur Session support ke liye explicit origins set kiya hai
import re

CORS(app, supports_credentials=True, origins=[
    "https://pre-incubation-ui.vercel.app",
    re.compile(r"https://pre-incubation.*\.vercel\.app"),
    "http://localhost:5173"
])

app.config['SESSION_COOKIE_SAMESITE'] = 'None'
app.config['SESSION_COOKIE_SECURE'] = True

# ======================================
# EMAIL CONFIGURATION
# ======================================
SMTP_SERVER = 'smtp.gmail.com'
SMTP_PORT = 587
SENDER_EMAIL = 'rohity8824@gmail.com'
SENDER_PASSWORD = 'raucdepbzisshhpx'
ADMIN_EMAIL = 'rohity8824@gmail.com'

# ===== EVALUATION SHEET: safely add column if it doesn't exist =====
def ensure_evaluation_column():
    conn = get_db_connection()
    try:
        conn.execute("ALTER TABLE startups ADD COLUMN evaluation_data TEXT")
        conn.commit()
    except Exception:
        pass  # column already exists, ignore
    conn.close()


# ======================================
# ADMIN CREDENTIALS (NEW)
# ======================================
ADMIN_USERNAME = os.environ.get('ADMIN_USERNAME', 'admin')
ADMIN_PASSWORD_HASH = generate_password_hash(os.environ.get('ADMIN_PASSWORD', 'changeme123'))

# ===== INCUBATION APPLICATIONS TABLE =====
def ensure_incubation_table():
    conn = get_db_connection()
    conn.execute('''
        CREATE TABLE IF NOT EXISTS incubation_applications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            startupName TEXT, email TEXT, mobileNo TEXT, state TEXT, city TEXT,
            sector TEXT, incubateeLevel TEXT, typeOfProgram TEXT, operationalModel TEXT,
            govtProgramme TEXT, msmeRegistered TEXT, dippRegistered TEXT, sdgGoals TEXT,
            description TEXT, pptFilename TEXT, submitted_at TEXT
        )
    ''')
    conn.commit()
    conn.close()

# ===== INCUBATION EVALUATION SHEET: safely add column if it doesn't exist =====
def ensure_incubation_eval_column():
    conn = get_db_connection()
    try:
        conn.execute("ALTER TABLE incubation_applications ADD COLUMN evaluation_data TEXT")
        conn.commit()
    except Exception:
        pass  # column already exists, ignore
    conn.close()

# ===== MULTIPLE EVALUATORS: separate table so each evaluator gets their own entry =====
def ensure_incubation_evaluations_table():
    conn = get_db_connection()
    conn.execute('''
        CREATE TABLE IF NOT EXISTS incubation_evaluations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            application_id INTEGER NOT NULL,
            evaluator_name TEXT NOT NULL,
            evaluation_data TEXT,
            updated_at TEXT
        )
    ''')
    conn.commit()
    conn.close()

# One-time migration: move any old single-evaluation data (saved before multi-evaluator
# support existed) into the new incubation_evaluations table so it isn't lost.
def migrate_old_incubation_evaluations():
    conn = get_db_connection()
    rows = conn.execute(
        "SELECT id, evaluation_data FROM incubation_applications WHERE evaluation_data IS NOT NULL AND evaluation_data != ''"
    ).fetchall()
    for r in rows:
        existing_count = conn.execute(
            "SELECT COUNT(*) as c FROM incubation_evaluations WHERE application_id = ?", (r['id'],)
        ).fetchone()['c']
        if existing_count == 0:
            try:
                parsed = json.loads(r['evaluation_data'])
                evaluator_name = (parsed.get('evaluatorName') or '').strip() or 'Unknown Evaluator'
                conn.execute(
                    "INSERT INTO incubation_evaluations (application_id, evaluator_name, evaluation_data, updated_at) VALUES (?, ?, ?, ?)",
                    (r['id'], evaluator_name, r['evaluation_data'], datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
                )
            except Exception:
                pass
    conn.commit()
    conn.close()

def try_sending_email(recipient, subject, html_content):
    try:
        msg = MIMEMultipart()
        msg['From'] = f"AIC Team <{SENDER_EMAIL}>"
        msg['To'] = recipient
        msg['Subject'] = subject
        
        msg.attach(MIMEText(html_content, 'html'))
            
        server = smtplib.SMTP(SMTP_SERVER, SMTP_PORT, timeout=4)
        server.starttls()
        server.login(SENDER_EMAIL, SENDER_PASSWORD)
        server.sendmail(SENDER_EMAIL, recipient, msg.as_string())
        server.quit()
        print(f"--> [SMTP SUCCESS] Sent to {recipient}")
    except Exception as e:
        print(f"--> [SMTP LOG] Mail to {recipient} skipped: {str(e)}")

# ======================================
# AUTH DECORATOR (NEW)
# ======================================
def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get('logged_in'):
            return jsonify({"error": "Unauthorized. Please login."}), 401
        return f(*args, **kwargs)
    return decorated

# ======================================
# DATABASE HELPER FUNCTION
# ======================================
def get_db_connection():
    conn = sqlite3.connect('startups.db', timeout=30)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db_connection()
    conn.execute('''
    CREATE TABLE IF NOT EXISTS startups (
        id INTEGER PRIMARY KEY AUTOINCREMENT,

        -- Applicant Details
        name TEXT,
        email TEXT,
        gender TEXT,
        dob TEXT,
        address TEXT,
        contact_number TEXT,
        native_state TEXT,
        highest_qualification TEXT,
        professional_experience TEXT,

        -- Startup Details
        startup_name TEXT,
        company_type TEXT,
        incorporation_date TEXT,
        cin TEXT,
        office_address TEXT,
        gst_number TEXT,
        dpiit_number TEXT,
        sector TEXT,
        startup_stage TEXT,
        problem_statement TEXT,
        value_proposition TEXT,
        usp TEXT,
        target_customer TEXT,
        competitors TEXT,
        scale_up_plan TEXT,
        revenue_model TEXT,
        market_size TEXT,
        website_url TEXT,
        social_media_links TEXT,
        video_url TEXT,
        govt_support TEXT,
        seed_support TEXT,

        -- Team Details
        founder_name TEXT,
        co_founder_name TEXT,
        team_emails TEXT,
        team_contacts TEXT,
        linkedin_profiles TEXT,
        full_time_employees TEXT,

        -- Incubator Requirement
        why_applying TEXT,
        expectations TEXT,
        funds_required TEXT,
        funding_requirement TEXT,

        -- File uploads (existing)
        pitch_deck TEXT,
        resume TEXT,
        pan_card TEXT,
        certificate TEXT,
        business_plan TEXT,
        other_document TEXT,

        status TEXT DEFAULT 'Pending'
    )
    ''')
    conn.commit()
    conn.close()

init_db()
def migrate_db():
    conn = get_db_connection()
    cursor = conn.cursor()
    new_columns = [
        ("pitch_date", "TEXT"),
        ("pitch_time", "TEXT"),
        ("pitch_link", "TEXT"),
        ("certificate_status", "TEXT DEFAULT 'Not Issued'"),
        ("is_active", "TEXT DEFAULT 'Yes'")
    ]
    for col_name, col_type in new_columns:
        try:
            cursor.execute(f"ALTER TABLE startups ADD COLUMN {col_name} {col_type}")
        except sqlite3.OperationalError:
            pass
    conn.commit()
    conn.close()

migrate_db()

UPLOAD_FOLDER = 'uploads'
if not os.path.exists(UPLOAD_FOLDER):
    os.makedirs(UPLOAD_FOLDER)

APPLICANT_DATA_FOLDER = 'applicant_data'
if not os.path.exists(APPLICANT_DATA_FOLDER):
    os.makedirs(APPLICANT_DATA_FOLDER)

app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER

# ======================================
# ROUTES
# ======================================
@app.route('/')
def home():
    return "Backend Live - Multi-Template Active"

# --- AUTH ROUTES (NEW) ---
@app.route('/login', methods=['POST'])
def login():
    data = request.json
    username = data.get('username')
    password = data.get('password')
    if username == ADMIN_USERNAME and check_password_hash(ADMIN_PASSWORD_HASH, password):
        session['logged_in'] = True
        session.permanent = True
        return jsonify({"message": "Login successful"}), 200
    return jsonify({"error": "Invalid username or password"}), 401

@app.route('/logout', methods=['POST'])
def logout():
    session.clear()
    return jsonify({"message": "Logged out"}), 200

@app.route('/check-auth', methods=['GET'])
def check_auth():
    return jsonify({"logged_in": bool(session.get('logged_in'))}), 200

# --- PUBLIC ROUTE ---
# --- DUPLICATE EMAIL CHECK (public, used before submit) ---
@app.route('/check-duplicate/pre-incubation', methods=['GET'])
def check_duplicate_pre():
    email = (request.args.get('email') or '').strip().lower()
    if not email:
        return jsonify({"exists": False}), 200
    conn = get_db_connection()
    row = conn.execute("SELECT id FROM startups WHERE LOWER(email) = ?", (email,)).fetchone()
    conn.close()
    return jsonify({"exists": bool(row)}), 200

@app.route('/check-duplicate/incubation', methods=['GET'])
def check_duplicate_incubation():
    email = (request.args.get('email') or '').strip().lower()
    if not email:
        return jsonify({"exists": False}), 200
    conn = get_db_connection()
    row = conn.execute("SELECT id FROM incubation_applications WHERE LOWER(email) = ?", (email,)).fetchone()
    conn.close()
    return jsonify({"exists": bool(row)}), 200

@app.route('/register', methods=['POST'])
def register():
    try:
        # Applicant Details
        name = request.form.get('name')
        email = request.form.get('email')
        gender = request.form.get('gender')
        dob = request.form.get('dob')
        address = request.form.get('address')
        contact_number = request.form.get('contactNumber')
        native_state = request.form.get('nativeState')
        highest_qualification = request.form.get('highestQualification')
        professional_experience = request.form.get('professionalExperience')

        # Startup Details
        startup_name = request.form.get('startupName')
        company_type = request.form.get('companyType')
        incorporation_date = request.form.get('incorporationDate')
        cin = request.form.get('cin')
        office_address = request.form.get('officeAddress')
        gst_number = request.form.get('gstNumber')
        dpiit_number = request.form.get('dpiitNumber')
        sector = request.form.get('sector')
        startup_stage = request.form.get('startupStage')
        problem_statement = request.form.get('problemStatement')
        value_proposition = request.form.get('valueProposition')
        usp = request.form.get('usp')
        target_customer = request.form.get('targetCustomer')
        competitors = request.form.get('competitors')
        scale_up_plan = request.form.get('scaleUpPlan')
        revenue_model = request.form.get('revenueModel')
        market_size = request.form.get('marketSize')
        website_url = request.form.get('websiteUrl')
        social_media_links = request.form.get('socialMediaLinks')
        video_url = request.form.get('videoUrl')
        govt_support = request.form.get('govtSupport')
        seed_support = request.form.get('seedSupport')

        # Team Details
        founder_name = request.form.get('founderName')
        co_founder_name = request.form.get('coFounderName')
        team_emails = request.form.get('teamEmails')
        team_contacts = request.form.get('teamContacts')
        linkedin_profiles = request.form.get('linkedinProfiles')
        full_time_employees = request.form.get('fullTimeEmployees')

        # Incubator Requirement
        why_applying = request.form.get('whyApplying')
        expectations = request.form.get('expectations')
        funds_required = request.form.get('fundsRequired')
        funding_requirement = request.form.get('fundingRequirement')

        # Files
        required_files = ['pitchDeck', 'resume', 'panCard', 'certificate', 'businessPlan']
        for f in required_files:
            if f not in request.files:
                return jsonify({"error": f"{f} is missing"}), 400

        pitch_deck = request.files['pitchDeck']
        resume = request.files['resume']
        pan_card = request.files['panCard']
        certificate = request.files['certificate']
        business_plan = request.files['businessPlan']
        other_document = request.files.get('otherDocument')

        pitch_deck_name = secure_filename(pitch_deck.filename)
        resume_name = secure_filename(resume.filename)
        pan_card_name = secure_filename(pan_card.filename)
        certificate_name = secure_filename(certificate.filename)
        business_plan_name = secure_filename(business_plan.filename)
        other_document_name = secure_filename(other_document.filename) if other_document and other_document.filename else ""

        pitch_deck.save(os.path.join(app.config['UPLOAD_FOLDER'], pitch_deck_name))
        resume.save(os.path.join(app.config['UPLOAD_FOLDER'], resume_name))
        pan_card.save(os.path.join(app.config['UPLOAD_FOLDER'], pan_card_name))
        certificate.save(os.path.join(app.config['UPLOAD_FOLDER'], certificate_name))
        business_plan.save(os.path.join(app.config['UPLOAD_FOLDER'], business_plan_name))
        if other_document and other_document.filename:
            other_document.save(os.path.join(app.config['UPLOAD_FOLDER'], other_document_name))

        # Organized folder
        timestamp = int(datetime.now().timestamp())
        app_folder = os.path.join(APPLICANT_DATA_FOLDER, f"{startup_name}_{timestamp}")
        if not os.path.exists(app_folder):
            os.makedirs(app_folder)

        for fname in [pitch_deck_name, resume_name, pan_card_name, certificate_name, business_plan_name]:
            shutil.copy(os.path.join(app.config['UPLOAD_FOLDER'], fname), os.path.join(app_folder, fname))
        if other_document_name:
            shutil.copy(os.path.join(app.config['UPLOAD_FOLDER'], other_document_name), os.path.join(app_folder, other_document_name))

        details_file = os.path.join(app_folder, 'applicant_details.txt')
        with open(details_file, 'w') as f:
            f.write(f"Name: {name}\nEmail: {email}\nStartup Name: {startup_name}\n")
            f.write(f"Submission Date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\nStatus: Pending\n")

        conn = get_db_connection()
        cursor = conn.execute('''
            INSERT INTO startups (
                name, email, gender, dob, address, contact_number, native_state,
                highest_qualification, professional_experience,
                startup_name, company_type, incorporation_date, cin, office_address,
                gst_number, dpiit_number, sector, startup_stage, problem_statement,
                value_proposition, usp, target_customer, competitors, scale_up_plan,
                revenue_model, market_size, website_url, social_media_links, video_url,
                govt_support, seed_support,
                founder_name, co_founder_name, team_emails, team_contacts,
                linkedin_profiles, full_time_employees,
                why_applying, expectations, funds_required, funding_requirement,
                pitch_deck, resume, pan_card, certificate, business_plan, other_document
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        ''', (
            name, email, gender, dob, address, contact_number, native_state,
            highest_qualification, professional_experience,
            startup_name, company_type, incorporation_date, cin, office_address,
            gst_number, dpiit_number, sector, startup_stage, problem_statement,
            value_proposition, usp, target_customer, competitors, scale_up_plan,
            revenue_model, market_size, website_url, social_media_links, video_url,
            govt_support, seed_support,
            founder_name, co_founder_name, team_emails, team_contacts,
            linkedin_profiles, full_time_employees,
            why_applying, expectations, funds_required, funding_requirement,
            pitch_deck_name, resume_name, pan_card_name, certificate_name, business_plan_name, other_document_name
        ))
        conn.commit()
        conn.close()

        # 1. USER MAIL TEMPLATE
        user_html = f"""
        <div style="font-family: Arial, sans-serif; padding: 20px; color: #333;">
            <h2 style="color: #1a73e8;">AIC Pre-Incubation Application Submitted</h2>
            <p>Hello <b>{founder_name}</b>,</p>
            <p>Your startup application has been submitted successfully.</p>
            <hr style="border: 0; border-top: 1px solid #eee;" />
            <p><b>Startup Name:</b> {startup_name}</p>
            <p><b>Sector:</b> {sector}</p>
            <p><b>Uploaded Pitch Deck:</b> {pitch_deck_name}</p>
            <hr style="border: 0; border-top: 1px solid #eee;" />
            <p>Thank you for applying to the AIC Pre-Incubation Program.</p>
            <p>Regards,<br><b>AIC Team</b></p>
        </div>
        """
        try_sending_email(email, 'AIC Pre-Incubation Application Submitted', user_html)

        # 2. ADMIN MAIL TEMPLATE
        admin_html = f"""
        <div style="font-family: Arial, sans-serif; padding: 20px; color: #333; border-left: 4px solid #f44336;">
            <h2 style="color: #f44336;">New Startup Registration Alert</h2>
            <p>An application has been received for the Pre-Incubation portal:</p>
            <table style="width: 100%; border-collapse: collapse;">
                <tr><td style="padding: 8px; border-bottom: 1px solid #eee;"><b>Startup Name:</b></td><td style="padding: 8px; border-bottom: 1px solid #eee;">{startup_name}</td></tr>
                <tr><td style="padding: 8px; border-bottom: 1px solid #eee;"><b>Founder Name:</b></td><td style="padding: 8px; border-bottom: 1px solid #eee;">{founder_name}</td></tr>
                <tr><td style="padding: 8px; border-bottom: 1px solid #eee;"><b>Email Address:</b></td><td style="padding: 8px; border-bottom: 1px solid #eee;">{email}</td></tr>
                <tr><td style="padding: 8px; border-bottom: 1px solid #eee;"><b>Sector:</b></td><td style="padding: 8px; border-bottom: 1px solid #eee;">{sector}</td></tr>
            </table>
            <p>Please log in to the admin dashboard to review the uploaded documents.</p>
        </div>
        """
        try_sending_email(ADMIN_EMAIL, f'ALERT: New Startup Registered - {startup_name}', admin_html)
        return jsonify({"message": "Application Submitted Successfully!"}), 200

    except Exception as e:
        print("CRITICAL ERROR:", str(e))
        return jsonify({"error": f"Server Error: {str(e)}"}), 500

# --- PROTECTED ROUTES (WITH @login_required) ---
@app.route('/startups', methods=['GET'])
@login_required
def get_startups():
    conn = get_db_connection()
    rows = conn.execute("SELECT * FROM startups").fetchall()
    conn.close()
    return jsonify([dict(row) for row in rows])

@app.route('/download/<filename>', methods=['GET'])
@login_required
def download_file(filename):
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename, as_attachment=False)

@app.route('/download-folder/<int:id>', methods=['GET'])
@login_required
def download_folder(id):
    conn = get_db_connection()
    startup = conn.execute("SELECT * FROM startups WHERE id = ?", (id,)).fetchone()
    conn.close()
    
    if not startup:
        return jsonify({"error": "Application not found"}), 404
    
    startup_name = startup['startup_name']
    app_folders = [f for f in os.listdir(APPLICANT_DATA_FOLDER) if f.startswith(startup_name)]
    
    if not app_folders:
        return jsonify({"error": "Folder not found"}), 404
    
    app_folder = os.path.join(APPLICANT_DATA_FOLDER, app_folders[0])
    zip_filename = f"{startup_name}_{id}.zip"
    zip_path = os.path.join(app.config['UPLOAD_FOLDER'], zip_filename[:-4])
    
    shutil.make_archive(zip_path, 'zip', app_folder)
    
    return send_from_directory(app.config['UPLOAD_FOLDER'], zip_filename, as_attachment=True)

@app.route('/update-status/<int:id>', methods=['POST'])
@login_required
def update_status(id):
    data = request.json
    if not data or 'status' not in data:
        return jsonify({"error": "Status is required"}), 400

    status = data.get('status')
    conn = get_db_connection()
    startup = conn.execute("SELECT * FROM startups WHERE id = ?", (id,)).fetchone()
    
    if not startup:
        conn.close()
        return jsonify({"error": "Startup not found"}), 404

    conn.execute("UPDATE startups SET status = ? WHERE id = ?", (status, id))
    conn.commit()
    conn.close()

    # STATUS UPDATE MAIL TEMPLATE
    status_html = f"""
    <div style="font-family: Arial, sans-serif; padding: 20px; color: #333;">
        <h2>Startup Application Update</h2>
        <p>Hello <b>{startup['founder_name']}</b>,</p>
        <p>Your application for the startup <b>{startup['startup_name']}</b> has been reviewed.</p>
        <p style="font-size: 16px;">Current Status: <span style="font-weight: bold; color: #1a73e8;">{status}</span></p>
        <hr style="border: 0; border-top: 1px solid #eee;" />
        <p>Regards,<br><b>AIC Team</b></p>
    </div>
    """
    try_sending_email(startup["email"], f"Startup Application {status}", status_html)

    return jsonify({"message": f"Status Updated to {status}"}), 200

@app.route('/toggle-startup-active/<int:id>', methods=['POST'])
@login_required
def toggle_startup_active(id):
    conn = get_db_connection()
    startup = conn.execute("SELECT is_active FROM startups WHERE id = ?", (id,)).fetchone()
    if not startup:
        conn.close()
        return jsonify({"error": "Startup not found"}), 404
    new_val = "No" if (startup["is_active"] or "Yes") == "Yes" else "Yes"
    conn.execute("UPDATE startups SET is_active = ? WHERE id = ?", (new_val, id))
    conn.commit()
    conn.close()
    return jsonify({"message": "Updated", "is_active": new_val}), 200

@app.route('/update-pitching/<int:id>', methods=['POST'])
@login_required
def update_pitching(id):
    data = request.json
    pitch_date = data.get('pitch_date', '')
    pitch_time = data.get('pitch_time', '')
    pitch_link = data.get('pitch_link', '')

    conn = get_db_connection()
    startup = conn.execute("SELECT * FROM startups WHERE id = ?", (id,)).fetchone()
    if not startup:
        conn.close()
        return jsonify({"error": "Startup not found"}), 404

    conn.execute(
        "UPDATE startups SET pitch_date = ?, pitch_time = ?, pitch_link = ? WHERE id = ?",
        (pitch_date, pitch_time, pitch_link, id)
    )
    conn.commit()
    conn.close()
    return jsonify({"message": "Pitching details updated"}), 200

@app.route('/save-evaluation/<int:id>', methods=['POST'])
@login_required
def save_evaluation(id):
    data = request.json
    conn = get_db_connection()
    startup = conn.execute("SELECT * FROM startups WHERE id = ?", (id,)).fetchone()
    if not startup:
        conn.close()
        return jsonify({"error": "Startup not found"}), 404

    evaluation_json = json.dumps(data)
    conn.execute("UPDATE startups SET evaluation_data = ? WHERE id = ?", (evaluation_json, id))
    conn.commit()
    conn.close()
    return jsonify({"message": "Evaluation saved successfully"}), 200

@app.route('/update-certificate/<int:id>', methods=['POST'])
@login_required
def update_certificate(id):
    conn = get_db_connection()
    startup = conn.execute("SELECT * FROM startups WHERE id = ?", (id,)).fetchone()
    if not startup:
        conn.close()
        return jsonify({"error": "Startup not found"}), 404

    new_status = "Issued" if startup["certificate_status"] != "Issued" else "Not Issued"
    conn.execute("UPDATE startups SET certificate_status = ? WHERE id = ?", (new_status, id))
    conn.commit()
    conn.close()
    return jsonify({"message": f"Certificate {new_status}", "certificate_status": new_status}), 200
ensure_evaluation_column()
@app.route('/register-incubation', methods=['POST'])
def register_incubation():
    try:
        data = request.form
        ppt = request.files.get('pptFile')
        ppt_filename = ""
        if ppt:
            ppt_filename = secure_filename(f"{data.get('startupName','startup')}_{datetime.now().strftime('%Y%m%d%H%M%S')}_{ppt.filename}")
            ppt_folder = os.path.join(app.config['UPLOAD_FOLDER'], 'incubation_ppts')
            os.makedirs(ppt_folder, exist_ok=True)
            ppt.save(os.path.join(ppt_folder, ppt_filename))

        conn = get_db_connection()
        cursor = conn.execute('''
            INSERT INTO incubation_applications
            (startupName, email, mobileNo, state, city, sector, incubateeLevel, typeOfProgram, operationalModel, govtProgramme, msmeRegistered, dippRegistered, sdgGoals, description, pptFilename, submitted_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            data.get('startupName',''), data.get('email',''), data.get('mobileNo',''),
            data.get('state',''), data.get('city',''), data.get('sector',''),
            data.get('incubateeLevel',''), data.get('typeOfProgram',''), data.get('operationalModel',''),
            data.get('govtProgramme',''), data.get('msmeRegistered',''), data.get('dippRegistered',''),
            data.get('sdgGoals',''), data.get('description',''), ppt_filename,
            datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        ))
        new_id = cursor.lastrowid
        conn.commit()
        conn.close()
        return jsonify({"message": "Incubation application submitted successfully!", "id": new_id}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/incubation-applications', methods=['GET'])
@login_required
def get_incubation_applications():
    conn = get_db_connection()
    rows = conn.execute("SELECT * FROM incubation_applications ORDER BY id DESC").fetchall()
    result = []
    for r in rows:
        d = dict(r)
        evals = conn.execute(
            "SELECT evaluation_data FROM incubation_evaluations WHERE application_id = ?", (d['id'],)
        ).fetchall()
        totals = []
        for e in evals:
            try:
                parsed = json.loads(e['evaluation_data'])
                total = sum(int(v) for v in parsed.get('scores', {}).values() if v)
                totals.append(total)
            except Exception:
                pass
        d['eval_count'] = len(evals)
        d['eval_avg'] = round(sum(totals) / len(totals), 1) if totals else None
        result.append(d)
    conn.close()
    return jsonify(result), 200

@app.route('/download-incubation-ppt/<int:id>', methods=['GET'])
@login_required
def download_incubation_ppt(id):
    conn = get_db_connection()
    row = conn.execute("SELECT * FROM incubation_applications WHERE id = ?", (id,)).fetchone()
    conn.close()
    if not row or not row['pptFilename']:
        return jsonify({"error": "File not found"}), 404
    ppt_folder = os.path.join(app.config['UPLOAD_FOLDER'], 'incubation_ppts')
    return send_from_directory(ppt_folder, row['pptFilename'], as_attachment=True)

@app.route('/incubation-evaluations/<int:app_id>', methods=['GET'])
@login_required
def get_incubation_evaluations(app_id):
    conn = get_db_connection()
    rows = conn.execute(
        "SELECT * FROM incubation_evaluations WHERE application_id = ? ORDER BY updated_at DESC", (app_id,)
    ).fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows]), 200

@app.route('/delete-incubation-evaluation/<int:eval_id>', methods=['DELETE'])
@login_required
def delete_incubation_evaluation(eval_id):
    conn = get_db_connection()
    row = conn.execute("SELECT * FROM incubation_evaluations WHERE id = ?", (eval_id,)).fetchone()
    if not row:
        conn.close()
        return jsonify({"error": "Evaluation not found"}), 404
    conn.execute("DELETE FROM incubation_evaluations WHERE id = ?", (eval_id,))
    conn.commit()
    conn.close()
    return jsonify({"message": "Evaluation deleted"}), 200

@app.route('/save-incubation-evaluation/<int:id>', methods=['POST'])
@login_required
def save_incubation_evaluation(id):
    data = request.json
    evaluator_name = (data.get('evaluatorName') or '').strip()
    if not evaluator_name:
        return jsonify({"error": "Evaluator Name is required to save an evaluation"}), 400

    conn = get_db_connection()
    app_row = conn.execute("SELECT * FROM incubation_applications WHERE id = ?", (id,)).fetchone()
    if not app_row:
        conn.close()
        return jsonify({"error": "Application not found"}), 404

    evaluation_json = json.dumps(data)
    now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

    existing = conn.execute(
        "SELECT id FROM incubation_evaluations WHERE application_id = ? AND evaluator_name = ?",
        (id, evaluator_name)
    ).fetchone()

    if existing:
        conn.execute(
            "UPDATE incubation_evaluations SET evaluation_data = ?, updated_at = ? WHERE id = ?",
            (evaluation_json, now, existing['id'])
        )
    else:
        conn.execute(
            "INSERT INTO incubation_evaluations (application_id, evaluator_name, evaluation_data, updated_at) VALUES (?, ?, ?, ?)",
            (id, evaluator_name, evaluation_json, now)
        )
    conn.commit()
    conn.close()
    return jsonify({"message": "Evaluation saved successfully"}), 200

ensure_incubation_table()
ensure_incubation_eval_column()
ensure_incubation_evaluations_table()
migrate_old_incubation_evaluations()

# ======================================
# INCUBATED STARTUPS RECORDS: Startup CRM, Founder CRM, Document Repository
# ======================================

def ensure_startup_crm_table():
    conn = get_db_connection()
    conn.execute('''
        CREATE TABLE IF NOT EXISTS startup_crm (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            startup_id TEXT, startup_name TEXT, logo TEXT, founder TEXT, co_founder TEXT,
            email TEXT, phone TEXT, website TEXT, linkedin TEXT,
            startup_india_number TEXT, dpiit_number TEXT, cin TEXT, gst TEXT, pan TEXT,
            sector TEXT, sub_sector TEXT, technology TEXT, trl_level TEXT,
            incubation_stage TEXT, current_status TEXT, revenue TEXT, customers TEXT,
            employees TEXT, valuation TEXT, investment_raised TEXT, burn_rate TEXT, runway TEXT,
            assigned_mentor TEXT, assigned_rm TEXT, current_milestone TEXT,
            risk_score TEXT, graduation_score TEXT, next_review_date TEXT, remarks TEXT,
            city TEXT, address TEXT,
            created_at TEXT
        )
    ''')
    conn.commit()
    conn.close()

def ensure_startup_crm_extra_columns():
    conn = get_db_connection()
    for col in ["city", "address"]:
        try:
            conn.execute(f"ALTER TABLE startup_crm ADD COLUMN {col} TEXT")
            conn.commit()
        except Exception:
            pass
    conn.close()

def ensure_founder_crm_table():
    conn = get_db_connection()
    conn.execute('''
        CREATE TABLE IF NOT EXISTS founder_crm (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            founder_name TEXT, photo TEXT, email TEXT, phone TEXT, linkedin TEXT,
            education TEXT, experience TEXT, skills TEXT, startup TEXT, co_founder TEXT,
            equity TEXT, pan TEXT, aadhaar TEXT, kyc_status TEXT,
            meeting_history TEXT, mentorship_history TEXT, funding_history TEXT, performance_notes TEXT,
            created_at TEXT
        )
    ''')
    conn.commit()
    conn.close()

def ensure_document_repository_table():
    conn = get_db_connection()
    conn.execute('''
        CREATE TABLE IF NOT EXISTS document_repository (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            startup TEXT,
            pitch_deck TEXT, pan TEXT, gst TEXT, mou TEXT, aoa TEXT,
            startup_india TEXT, bank_statement TEXT, ip TEXT, agreements TEXT,
            reports TEXT, funding TEXT, investor_deck TEXT, meeting_minutes TEXT,
            created_at TEXT
        )
    ''')
    conn.commit()
    conn.close()

STARTUP_CRM_FIELDS = [
    ("startupId", "startup_id"), ("startupName", "startup_name"), ("logo", "logo"),
    ("founder", "founder"), ("coFounder", "co_founder"), ("email", "email"),
    ("phone", "phone"), ("website", "website"), ("linkedin", "linkedin"),
    ("startupIndiaNumber", "startup_india_number"), ("dpiitNumber", "dpiit_number"),
    ("cin", "cin"), ("gst", "gst"), ("pan", "pan"), ("sector", "sector"),
    ("subSector", "sub_sector"), ("technology", "technology"), ("trlLevel", "trl_level"),
    ("incubationStage", "incubation_stage"), ("currentStatus", "current_status"),
    ("revenue", "revenue"), ("customers", "customers"), ("employees", "employees"),
    ("valuation", "valuation"), ("investmentRaised", "investment_raised"),
    ("burnRate", "burn_rate"), ("runway", "runway"), ("assignedMentor", "assigned_mentor"),
    ("assignedRm", "assigned_rm"), ("currentMilestone", "current_milestone"),
    ("riskScore", "risk_score"), ("graduationScore", "graduation_score"),
    ("nextReviewDate", "next_review_date"), ("remarks", "remarks"),
    ("city", "city"), ("address", "address"),
]

FOUNDER_CRM_FIELDS = [
    ("founderName", "founder_name"), ("photo", "photo"), ("email", "email"),
    ("phone", "phone"), ("linkedin", "linkedin"), ("education", "education"),
    ("experience", "experience"), ("skills", "skills"), ("startup", "startup"),
    ("coFounder", "co_founder"), ("equity", "equity"), ("pan", "pan"),
    ("aadhaar", "aadhaar"), ("kycStatus", "kyc_status"),
    ("meetingHistory", "meeting_history"), ("mentorshipHistory", "mentorship_history"),
    ("fundingHistory", "funding_history"), ("performanceNotes", "performance_notes"),
]

DOCUMENT_REPO_FIELDS = [
    ("pitchDeck", "pitch_deck"), ("pan", "pan"), ("gst", "gst"), ("mou", "mou"),
    ("aoa", "aoa"), ("startupIndia", "startup_india"), ("bankStatement", "bank_statement"),
    ("ip", "ip"), ("agreements", "agreements"), ("reports", "reports"),
    ("funding", "funding"), ("investorDeck", "investor_deck"), ("meetingMinutes", "meeting_minutes"),
]

def insert_generic_record(table, fields_map, data):
    columns = [col for _, col in fields_map] + ["created_at"]
    values = [data.get(json_key, "") for json_key, _ in fields_map]
    values.append(datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
    placeholders = ",".join(["?"] * len(columns))
    conn = get_db_connection()
    conn.execute(f"INSERT INTO {table} ({','.join(columns)}) VALUES ({placeholders})", values)
    conn.commit()
    conn.close()

@app.route('/startup-crm', methods=['GET'])
@login_required
def get_startup_crm():
    conn = get_db_connection()
    rows = conn.execute("SELECT * FROM startup_crm ORDER BY id DESC").fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows]), 200

@app.route('/startup-crm', methods=['POST'])
@login_required
def add_startup_crm():
    data = request.form
    photo_filename = ""
    photo = request.files.get('logo')
    if photo and photo.filename:
        photo_folder = os.path.join(app.config['UPLOAD_FOLDER'], 'startup_photos')
        os.makedirs(photo_folder, exist_ok=True)
        photo_filename = secure_filename(f"{data.get('startupName','startup')}_{datetime.now().strftime('%Y%m%d%H%M%S')}_{photo.filename}")
        photo.save(os.path.join(photo_folder, photo_filename))

    columns = [col for _, col in STARTUP_CRM_FIELDS] + ["created_at"]
    values = []
    for json_key, col in STARTUP_CRM_FIELDS:
        if col == "logo":
            values.append(photo_filename)
        else:
            values.append(data.get(json_key, ""))
    values.append(datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
    placeholders = ",".join(["?"] * len(columns))
    conn = get_db_connection()
    conn.execute(f"INSERT INTO startup_crm ({','.join(columns)}) VALUES ({placeholders})", values)
    conn.commit()
    conn.close()
    return jsonify({"message": "Startup CRM record saved"}), 200

@app.route('/download-startup-photo/<int:id>', methods=['GET'])
@login_required
def download_startup_photo(id):
    conn = get_db_connection()
    row = conn.execute("SELECT logo FROM startup_crm WHERE id = ?", (id,)).fetchone()
    conn.close()
    if not row or not row['logo']:
        return jsonify({"error": "Photo not found"}), 404
    photo_folder = os.path.join(app.config['UPLOAD_FOLDER'], 'startup_photos')
    return send_from_directory(photo_folder, row['logo'], as_attachment=False)

@app.route('/founder-crm', methods=['GET'])
@login_required
def get_founder_crm():
    conn = get_db_connection()
    rows = conn.execute("SELECT * FROM founder_crm ORDER BY id DESC").fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows]), 200

@app.route('/founder-crm', methods=['POST'])
@login_required
def add_founder_crm():
    data = request.json
    insert_generic_record("founder_crm", FOUNDER_CRM_FIELDS, data)
    return jsonify({"message": "Founder CRM record saved"}), 200

@app.route('/document-repository', methods=['GET'])
@login_required
def get_document_repository():
    conn = get_db_connection()
    rows = conn.execute("SELECT * FROM document_repository ORDER BY id DESC").fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows]), 200

@app.route('/document-repository', methods=['POST'])
@login_required
def add_document_repository():
    startup = request.form.get('startup', '')
    doc_folder = os.path.join(app.config['UPLOAD_FOLDER'], 'documents')
    os.makedirs(doc_folder, exist_ok=True)

    saved = {}
    for form_key, col in DOCUMENT_REPO_FIELDS:
        f = request.files.get(form_key)
        if f and f.filename:
            fname = secure_filename(f"{startup}_{form_key}_{datetime.now().strftime('%Y%m%d%H%M%S')}_{f.filename}")
            f.save(os.path.join(doc_folder, fname))
            saved[col] = fname
        else:
            saved[col] = ""

    columns = ["startup"] + [col for _, col in DOCUMENT_REPO_FIELDS] + ["created_at"]
    values = [startup] + [saved[col] for _, col in DOCUMENT_REPO_FIELDS] + [datetime.now().strftime('%Y-%m-%d %H:%M:%S')]
    placeholders = ",".join(["?"] * len(columns))
    conn = get_db_connection()
    conn.execute(f"INSERT INTO document_repository ({','.join(columns)}) VALUES ({placeholders})", values)
    conn.commit()
    conn.close()
    return jsonify({"message": "Document set saved"}), 200

@app.route('/download-document/<int:id>/<field>', methods=['GET'])
@login_required
def download_document(id, field):
    allowed_fields = [col for _, col in DOCUMENT_REPO_FIELDS]
    if field not in allowed_fields:
        return jsonify({"error": "Invalid field"}), 400
    conn = get_db_connection()
    row = conn.execute(f"SELECT {field} FROM document_repository WHERE id = ?", (id,)).fetchone()
    conn.close()
    if not row or not row[field]:
        return jsonify({"error": "File not found"}), 404
    doc_folder = os.path.join(app.config['UPLOAD_FOLDER'], 'documents')
    return send_from_directory(doc_folder, row[field], as_attachment=True)

# ======================================
# INTERNSHIP APPLICATIONS
# ======================================
def ensure_internship_table():
    conn = get_db_connection()
    conn.execute('''
        CREATE TABLE IF NOT EXISTS internship_applications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT, email TEXT, phone TEXT,
            department TEXT, year_of_study TEXT, preferred_role TEXT,
            why_interested TEXT, skills_experience TEXT,
            hosteller_status TEXT, willing_late TEXT,
            cv_filename TEXT, submitted_at TEXT
        )
    ''')
    conn.commit()
    conn.close()

# Older DBs created before this field set existed: add any missing columns
# without touching rows that are already there.
def ensure_internship_columns():
    conn = get_db_connection()
    for col in ["department", "year_of_study", "preferred_role", "why_interested",
                "skills_experience", "hosteller_status", "willing_late", "cv_filename"]:
        try:
            conn.execute(f"ALTER TABLE internship_applications ADD COLUMN {col} TEXT")
            conn.commit()
        except Exception:
            pass  # column already exists, ignore
    conn.close()

@app.route('/register-internship', methods=['POST'])
def register_internship():
    try:
        name = (request.form.get('name') or '').strip()
        email = (request.form.get('email') or '').strip()
        phone = (request.form.get('phone') or '').strip()
        department = (request.form.get('department') or '').strip()
        year_of_study = (request.form.get('year_of_study') or '').strip()
        preferred_role = (request.form.get('preferred_role') or '').strip()
        why_interested = (request.form.get('why_interested') or '').strip()
        skills_experience = (request.form.get('skills_experience') or '').strip()
        hosteller_status = (request.form.get('hosteller_status') or '').strip()
        willing_late = (request.form.get('willing_late') or '').strip()

        required_fields = {
            "Full Name": name, "Email Address": email, "Phone Number": phone,
            "Department/Course": department, "Year of Study": year_of_study,
            "Preferred Role": preferred_role, "Why are you interested in this role": why_interested,
            "Relevant skills or experience": skills_experience,
            "Hosteller or Day Scholar": hosteller_status,
            "Willingness to stay late": willing_late,
        }
        missing = [label for label, value in required_fields.items() if not value]
        if missing:
            return jsonify({"error": f"These fields are required: {', '.join(missing)}"}), 400

        email_pattern = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
        if not email_pattern.match(email):
            return jsonify({"error": "Please provide a valid Email address"}), 400

        if not re.match(r"^[0-9]{10}$", phone):
            return jsonify({"error": "Please provide a valid 10-digit Phone Number"}), 400

        internship_folder = os.path.join(app.config['UPLOAD_FOLDER'], 'internship_files')
        os.makedirs(internship_folder, exist_ok=True)

        # CV / Portfolio upload is optional
        cv = request.files.get('cv')
        cv_filename = ""
        if cv and cv.filename:
            cv_filename = secure_filename(f"{name}_cv_{datetime.now().strftime('%Y%m%d%H%M%S')}_{cv.filename}")
            cv.save(os.path.join(internship_folder, cv_filename))

        conn = get_db_connection()
        cursor = conn.execute('''
            INSERT INTO internship_applications
                (name, email, phone, department, year_of_study, preferred_role,
                 why_interested, skills_experience, hosteller_status, willing_late,
                 cv_filename, submitted_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (name, email, phone, department, year_of_study, preferred_role,
              why_interested, skills_experience, hosteller_status, willing_late,
              cv_filename, datetime.now().strftime('%Y-%m-%d %H:%M:%S')))
        new_id = cursor.lastrowid
        conn.commit()
        conn.close()

        return jsonify({"message": "Internship application submitted successfully!", "id": new_id}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/internship-applications', methods=['GET'])
@login_required
def get_internship_applications():
    conn = get_db_connection()
    rows = conn.execute("SELECT * FROM internship_applications ORDER BY id DESC").fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows]), 200

@app.route('/download-internship-file/<int:id>/<field>', methods=['GET'])
@login_required
def download_internship_file(id, field):
    if field not in ["cv_filename"]:
        return jsonify({"error": "Invalid field"}), 400
    conn = get_db_connection()
    row = conn.execute(f"SELECT {field} FROM internship_applications WHERE id = ?", (id,)).fetchone()
    conn.close()
    if not row or not row[field]:
        return jsonify({"error": "File not found"}), 404
    internship_folder = os.path.join(app.config['UPLOAD_FOLDER'], 'internship_files')
    return send_from_directory(internship_folder, row[field], as_attachment=True)

# Public download for the applicant right after they submit — requires the email
# on the record to match, so a random ID guess alone can't pull someone else's file.
@app.route('/download-internship-file-public/<int:id>/<field>', methods=['GET'])
def download_internship_file_public(id, field):
    if field not in ["cv_filename"]:
        return jsonify({"error": "Invalid field"}), 400
    email = (request.args.get('email') or '').strip().lower()
    conn = get_db_connection()
    row = conn.execute(f"SELECT {field}, email FROM internship_applications WHERE id = ?", (id,)).fetchone()
    conn.close()
    if not row or not row[field]:
        return jsonify({"error": "File not found"}), 404
    if not email or email != (row['email'] or '').strip().lower():
        return jsonify({"error": "Unauthorized"}), 403
    internship_folder = os.path.join(app.config['UPLOAD_FOLDER'], 'internship_files')
    return send_from_directory(internship_folder, row[field], as_attachment=True)

# ======================================
# GENERIC MODULE RECORDS SYSTEM
# Powers: Enquiries (Pre-Incubation/Incubation/Internship), Events, MoU, AIM,
# SISFS Scheme, Coworking Area, Device/Facility Use — one table, one set of
# routes, reused everywhere via a "module" + "category" key instead of a new
# table per dashboard section.
# ======================================

def ensure_module_records_table():
    conn = get_db_connection()
    conn.execute('''
        CREATE TABLE IF NOT EXISTS module_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            module TEXT, category TEXT,
            title TEXT, description TEXT,
            contact_name TEXT, contact_email TEXT, contact_phone TEXT,
            record_date TEXT, status TEXT, notes TEXT, attachment TEXT,
            created_at TEXT
        )
    ''')
    conn.commit()
    conn.close()

@app.route('/module-records', methods=['GET'])
@login_required
def get_module_records():
    module = request.args.get('module', '')
    category = request.args.get('category', '')
    conn = get_db_connection()
    rows = conn.execute(
        "SELECT * FROM module_records WHERE module = ? AND category = ? ORDER BY id DESC",
        (module, category)
    ).fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows]), 200

@app.route('/module-records-counts', methods=['GET'])
@login_required
def get_module_records_counts():
    conn = get_db_connection()
    rows = conn.execute(
        "SELECT module, category, COUNT(*) as cnt FROM module_records GROUP BY module, category"
    ).fetchall()
    conn.close()
    result = {}
    for r in rows:
        result.setdefault(r['module'], {})[r['category']] = r['cnt']
    return jsonify(result), 200

@app.route('/module-records', methods=['POST'])
@login_required
def add_module_record():
    module = request.form.get('module', '')
    category = request.form.get('category', '')
    if not module or not category:
        return jsonify({"error": "module and category are required"}), 400

    title = request.form.get('title', '')
    description = request.form.get('description', '')
    contact_name = request.form.get('contactName', '')
    contact_email = request.form.get('contactEmail', '')
    contact_phone = request.form.get('contactPhone', '')
    record_date = request.form.get('recordDate', '')
    status = request.form.get('status', '')
    notes = request.form.get('notes', '')

    attachment_filename = ""
    attachment = request.files.get('attachment')
    if attachment and attachment.filename:
        folder = os.path.join(app.config['UPLOAD_FOLDER'], 'module_records')
        os.makedirs(folder, exist_ok=True)
        attachment_filename = secure_filename(
            f"{module}_{category}_{datetime.now().strftime('%Y%m%d%H%M%S')}_{attachment.filename}"
        )
        attachment.save(os.path.join(folder, attachment_filename))

    conn = get_db_connection()
    conn.execute('''
        INSERT INTO module_records
        (module, category, title, description, contact_name, contact_email, contact_phone, record_date, status, notes, attachment, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', (
        module, category, title, description, contact_name, contact_email, contact_phone,
        record_date, status, notes, attachment_filename, datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    ))
    conn.commit()
    conn.close()
    return jsonify({"message": "Record saved"}), 200

@app.route('/module-records/<int:id>', methods=['DELETE'])
@login_required
def delete_module_record(id):
    conn = get_db_connection()
    conn.execute("DELETE FROM module_records WHERE id = ?", (id,))
    conn.commit()
    conn.close()
    return jsonify({"message": "Deleted"}), 200

@app.route('/download-module-attachment/<int:id>', methods=['GET'])
@login_required
def download_module_attachment(id):
    conn = get_db_connection()
    row = conn.execute("SELECT attachment FROM module_records WHERE id = ?", (id,)).fetchone()
    conn.close()
    if not row or not row['attachment']:
        return jsonify({"error": "File not found"}), 404
    folder = os.path.join(app.config['UPLOAD_FOLDER'], 'module_records')
    return send_from_directory(folder, row['attachment'], as_attachment=True)

# ======================================
# PAST INTERN FLAG (for Internship > Past Interns tab)
# ======================================

def ensure_internship_past_column():
    conn = get_db_connection()
    try:
        conn.execute("ALTER TABLE internship_applications ADD COLUMN is_past_intern TEXT DEFAULT 'No'")
        conn.commit()
    except Exception:
        pass
    conn.close()

@app.route('/toggle-past-intern/<int:id>', methods=['POST'])
@login_required
def toggle_past_intern(id):
    conn = get_db_connection()
    row = conn.execute("SELECT * FROM internship_applications WHERE id = ?", (id,)).fetchone()
    if not row:
        conn.close()
        return jsonify({"error": "Not found"}), 404
    new_val = "No" if row["is_past_intern"] == "Yes" else "Yes"
    conn.execute("UPDATE internship_applications SET is_past_intern = ? WHERE id = ?", (new_val, id))
    conn.commit()
    conn.close()
    return jsonify({"message": "Updated", "is_past_intern": new_val}), 200

# ---------------- Mentorship Dashboard records ----------------
def ensure_mentorship_table():
    conn = get_db_connection()
    conn.execute('''
        CREATE TABLE IF NOT EXISTS mentorship_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            data TEXT,
            created_at TEXT
        )
    ''')
    conn.commit()
    conn.close()

@app.route('/mentorship-records', methods=['GET'])
@login_required
def get_mentorship_records():
    conn = get_db_connection()
    rows = conn.execute("SELECT * FROM mentorship_records ORDER BY id DESC").fetchall()
    conn.close()
    result = []
    for r in rows:
        try:
            record = json.loads(r["data"] or "{}")
        except Exception:
            record = {}
        record["id"] = r["id"]
        record["created_at"] = r["created_at"]
        result.append(record)
    return jsonify(result), 200

MENTORSHIP_REQUIRED = [
    "Name", "Email", "Contact Number", "Age", "Location", "Educational Qualification",
    "Areas of Expertise", "Sectors of Interest", "Current Position and Organization",
    "Currently Serving as Mentor", "Statement of Purpose", "Total Professional Experience",
    "Mentoring Experience", "Further Details", "Mentoring Style", "LinkedIn Profile Link",
]

@app.route('/mentorship-records', methods=['POST'])
@login_required
def add_mentorship_record():
    try:
        form = request.form
        missing = [k for k in MENTORSHIP_REQUIRED if not (form.get(k) or '').strip()]
        if missing:
            return jsonify({"error": f"These fields are required: {', '.join(missing)}"}), 400

        email = form.get("Email").strip()
        if not re.match(r"^[^\s@]+@[^\s@]+\.[^\s@]+$", email):
            return jsonify({"error": "Please provide a valid Email address"}), 400

        profile = request.files.get('profile')
        if not profile or not profile.filename:
            return jsonify({"error": "Please upload your Profile"}), 400

        folder = os.path.join(app.config['UPLOAD_FOLDER'], 'mentorship_files')
        os.makedirs(folder, exist_ok=True)
        profile_filename = secure_filename(
            f"{form.get('Name').strip()}_profile_{datetime.now().strftime('%Y%m%d%H%M%S')}_{profile.filename}"
        )
        profile.save(os.path.join(folder, profile_filename))

        clean = {k: (form.get(k) or '').strip() for k in MENTORSHIP_REQUIRED}
        clean["Assigned Startups"] = (form.get("Assigned Startups") or '').strip()
        clean["profile_filename"] = profile_filename

        created_at = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        conn = get_db_connection()
        cursor = conn.execute(
            "INSERT INTO mentorship_records (data, created_at) VALUES (?, ?)",
            (json.dumps(clean), created_at)
        )
        new_id = cursor.lastrowid
        conn.commit()
        conn.close()
        return jsonify({"message": "Mentorship record saved", "id": new_id, "created_at": created_at}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/mentorship-records/<int:id>/profile', methods=['GET'])
@login_required
def download_mentorship_profile(id):
    conn = get_db_connection()
    row = conn.execute("SELECT data FROM mentorship_records WHERE id = ?", (id,)).fetchone()
    conn.close()
    if not row:
        return jsonify({"error": "Record not found"}), 404
    try:
        filename = json.loads(row["data"] or "{}").get("profile_filename")
    except Exception:
        filename = None
    if not filename:
        return jsonify({"error": "File not found"}), 404
    folder = os.path.join(app.config['UPLOAD_FOLDER'], 'mentorship_files')
    return send_from_directory(folder, filename, as_attachment=True)

@app.route('/mentorship-records/<int:id>', methods=['DELETE'])
@login_required
def delete_mentorship_record(id):
    conn = get_db_connection()
    conn.execute("DELETE FROM mentorship_records WHERE id = ?", (id,))
    conn.commit()
    conn.close()
    return jsonify({"message": "Deleted"}), 200

ensure_mentorship_table()
ensure_startup_crm_table()
ensure_startup_crm_extra_columns()
ensure_founder_crm_table()
ensure_document_repository_table()
ensure_internship_table()
ensure_internship_columns()
ensure_module_records_table()
ensure_internship_past_column()

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host="0.0.0.0", port=port, debug=True)
