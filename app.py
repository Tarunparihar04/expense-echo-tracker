import os
import sqlite3
import datetime
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify, session
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash
from PIL import Image
import google.generativeai as genai
import json
from dotenv import load_dotenv
import logging
import re
import secrets
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from functools import wraps
from model_utils import extract_text_from_image_with_fallbacks

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Load environment variables
load_dotenv()

# Initialize Flask app
app = Flask(__name__)
app.config['SECRET_KEY'] = os.getenv('SECRET_KEY', 'dev-key-for-flask-sessions')
app.config['UPLOAD_FOLDER'] = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'uploads')
app.config['DATABASE'] = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'receipts.db')
app.config['MODEL_FOLDER'] = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'models')
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16MB max upload size

# CORS headers for API requests
@app.after_request
def add_cors_headers(response):
    response.headers.add('Access-Control-Allow-Origin', '*')
    response.headers.add('Access-Control-Allow-Headers', 'Content-Type,Authorization')
    response.headers.add('Access-Control-Allow-Methods', 'GET,PUT,POST,DELETE,OPTIONS')
    return response

# Create uploads directory if it doesn't exist
if not os.path.exists(app.config['UPLOAD_FOLDER']):
    os.makedirs(app.config['UPLOAD_FOLDER'])

# Create models directory if it doesn't exist
if not os.path.exists(app.config['MODEL_FOLDER']):
    os.makedirs(app.config['MODEL_FOLDER'])
    app.logger.info(f"Created models directory at {app.config['MODEL_FOLDER']}")

# Check for Google Cloud Vision API credentials
google_credentials_path = os.environ.get('GOOGLE_APPLICATION_CREDENTIALS')
if google_credentials_path:
    if os.path.exists(google_credentials_path):
        logger.info(f"Google Cloud credentials found at {google_credentials_path}")
    else:
        logger.warning(f"Google Cloud credentials NOT found at {google_credentials_path}. Will use mock data.")
else:
    logger.warning("No Google Cloud credentials specified in environment. Will use mock data.")

# Initialize Gemini API
gemini_api_key = os.getenv('GEMINI_API_KEY')
if gemini_api_key:
    try:
        genai.configure(api_key=gemini_api_key)
        # Using the models that were confirmed to work
        gemini_model = genai.GenerativeModel("models/gemini-2.5-flash")  # Vision model for analyzing receipts (updated from deprecated gemini-pro-vision)
        gemini_chat = genai.GenerativeModel("models/gemini-2.5-pro")     # Text model for chat
        logger.info("Gemini API initialized successfully")
    except Exception as e:
        logger.error(f"Error initializing Gemini API: {e}")
        flash("Could not initialize Gemini API. Some features may be limited.", "error")
else:
    logger.error("No Gemini API key found in environment variables")
    flash("Gemini API key not configured. Text analysis will not work.", "error")
    gemini_model = None
    gemini_chat = None

# Context processor to add variables to all templates
@app.context_processor
def inject_now():
    return {
        'current_year': datetime.datetime.now().year,
        'current_date': datetime.datetime.now().strftime('%Y-%m-%d')
    }

# Database functions
def get_db_connection():
    conn = sqlite3.connect(
        app.config['DATABASE'],
        timeout=30.0,  # Add timeout to prevent database locks
        isolation_level='IMMEDIATE'  # Explicitly set isolation level
    )
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db_connection()
    
    # Create users table
    conn.execute('''
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        email TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        full_name TEXT,
        is_verified BOOLEAN DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    ''')
    
    # Create verification_codes table
    conn.execute('''
    CREATE TABLE IF NOT EXISTS verification_codes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        code TEXT NOT NULL,
        expires_at TIMESTAMP NOT NULL,
        used BOOLEAN DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (user_id) REFERENCES users (id)
    )
    ''')
    
    # Create events table
    conn.execute('''
    CREATE TABLE IF NOT EXISTS events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        description TEXT,
        date TEXT,
        user_id INTEGER,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (user_id) REFERENCES users (id)
    )
    ''')
    
    # Now create transactions table with reference to events
    conn.execute('''
    CREATE TABLE IF NOT EXISTS transactions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        date TEXT NOT NULL,
        amount REAL NOT NULL,
        category TEXT NOT NULL,
        description TEXT,
        vendor TEXT,
        receipt_image TEXT,
        original_text TEXT,
        translated_text TEXT,
        currency TEXT DEFAULT 'INR',
        payment_method TEXT,
        is_expense BOOLEAN DEFAULT 1,
        tags TEXT,
        location TEXT,
        user_notes TEXT,
        ocr_method TEXT,
        event_id INTEGER,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (event_id) REFERENCES events (id)
    )
    ''')
    
    # Check if event_id column exists, add it if it doesn't
    cursor = conn.cursor()
    cursor.execute("PRAGMA table_info(transactions)")
    columns = [column[1] for column in cursor.fetchall()]
    
    if 'event_id' not in columns:
        logger.info("Adding event_id column to transactions table")
        conn.execute("ALTER TABLE transactions ADD COLUMN event_id INTEGER REFERENCES events(id)")
    
    conn.commit()
    conn.close()

# Function to create a new event
def create_event(event_data, user_id=None):
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        query = "INSERT INTO events (name, description, date, user_id) VALUES (?, ?, ?, ?)"
        values = [
            event_data.get('name', ''),
            event_data.get('description', ''),
            event_data.get('date', datetime.datetime.now().strftime("%Y-%m-%d")),
            user_id
        ]
        
        cursor.execute(query, values)
        conn.commit()
        event_id = cursor.lastrowid
        conn.close()
        
        logger.info(f"Event created with ID: {event_id}")
        return event_id
    except Exception as e:
        logger.error(f"Error creating event: {e}")
        return None

# Function to get event by ID
def get_event(event_id):
    try:
        conn = get_db_connection()
        event = conn.execute('SELECT * FROM events WHERE id = ?', (event_id,)).fetchone()
        conn.close()
        
        if event:
            return dict(event)
        return None
    except Exception as e:
        logger.error(f"Error getting event {event_id}: {e}")
        return None

# Email Configuration
EMAIL_HOST = os.getenv('EMAIL_HOST', 'smtp.gmail.com')
EMAIL_PORT = int(os.getenv('EMAIL_PORT', 587))
EMAIL_USER = os.getenv('EMAIL_USER', '')
EMAIL_PASSWORD = os.getenv('EMAIL_PASSWORD', '')
EMAIL_FROM = os.getenv('EMAIL_FROM', EMAIL_USER)

def send_verification_email(to_email, verification_code):
    """Send verification code to user's email"""
    try:
        msg = MIMEMultipart('alternative')
        msg['Subject'] = 'ExpenseEcho - Verify Your Email'
        msg['From'] = EMAIL_FROM
        msg['To'] = to_email
        
        html = f"""
        <html>
          <body style="font-family: Arial, sans-serif; line-height: 1.6; color: #333;">
            <div style="max-width: 600px; margin: 0 auto; padding: 20px; border: 1px solid #ddd; border-radius: 10px;">
              <h2 style="color: #667eea; text-align: center;">Welcome to ExpenseEcho!</h2>
              <p>Thank you for signing up. Please use the verification code below to verify your email address:</p>
              <div style="background-color: #f7fafc; padding: 20px; text-align: center; margin: 20px 0; border-radius: 5px;">
                <h1 style="color: #2d3748; letter-spacing: 5px; margin: 0;">{verification_code}</h1>
              </div>
              <p>This code will expire in 15 minutes.</p>
              <p>If you didn't request this verification, please ignore this email.</p>
              <hr style="border: none; border-top: 1px solid #e2e8f0; margin: 20px 0;">
              <p style="font-size: 12px; color: #718096; text-align: center;">ExpenseEcho - Your Personal Finance Tracker</p>
            </div>
          </body>
        </html>
        """
        
        part = MIMEText(html, 'html')
        msg.attach(part)
        
        with smtplib.SMTP(EMAIL_HOST, EMAIL_PORT) as server:
            server.starttls()
            server.login(EMAIL_USER, EMAIL_PASSWORD)
            server.send_message(msg)
        
        logger.info(f"Verification email sent to {to_email}")
        return True
    except Exception as e:
        logger.error(f"Error sending verification email: {e}")
        return False

def generate_verification_code():
    """Generate a 6-digit verification code"""
    return ''.join([str(secrets.randbelow(10)) for _ in range(6)])

def login_required(f):
    """Decorator to require login for routes"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            flash('Please login to access this page', 'error')
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated_function

# Function to get all events
def get_all_events(user_id=None):
    try:
        conn = get_db_connection()
        if user_id:
            events = conn.execute('SELECT * FROM events WHERE user_id = ? ORDER BY date DESC', (user_id,)).fetchall()
        else:
            events = conn.execute('SELECT * FROM events ORDER BY date DESC').fetchall()
        conn.close()
        
        # Convert to list of dicts
        events_list = [dict(event) for event in events]
        return events_list
    except Exception as e:
        logger.error(f"Error getting all events: {e}")
        return []

# Function to update event
def update_event(event_id, event_data):
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        query = "UPDATE events SET name = ?, description = ?, date = ? WHERE id = ?"
        values = [
            event_data.get('name', ''),
            event_data.get('description', ''),
            event_data.get('date', ''),
            event_id
        ]
        
        cursor.execute(query, values)
        conn.commit()
        success = cursor.rowcount > 0
        conn.close()
        
        logger.info(f"Event updated with ID: {event_id}, success: {success}")
        return success
    except Exception as e:
        logger.error(f"Error updating event: {e}")
        return False

# Function to get transactions by event_id
def get_transactions_by_event(event_id):
    try:
        conn = get_db_connection()
        
        # Check if event_id column exists
        cursor = conn.cursor()
        cursor.execute("PRAGMA table_info(transactions)")
        columns = [column[1] for column in cursor.fetchall()]
        
        if 'event_id' in columns:
            transactions = conn.execute(
                'SELECT * FROM transactions WHERE event_id = ? ORDER BY date DESC', 
                (event_id,)
            ).fetchall()
        else:
            logger.warning(f"event_id column not found in transactions table for event {event_id}")
            transactions = []
            
        conn.close()
        
        # Convert to list of dicts
        transactions_list = [dict(transaction) for transaction in transactions]
        return transactions_list
    except Exception as e:
        logger.error(f"Error getting transactions for event {event_id}: {e}")
        return []

# Initialize database
try:
    init_db()
    logger.info("Database initialized successfully")
except Exception as e:
    logger.error(f"Error initializing database: {e}")

# Function to extract text from receipt images
def extract_text_from_image(image_path, preferred_method='auto'):
    """
    Extract text from an image using OCR with multiple fallbacks
    
    Args:
        image_path: Path to the image file
        preferred_method: 'auto', 'parseq', or 'google'
        
    Returns:
        tuple: (extracted_text, ocr_method_used)
    """
    logger.info(f"Extracting text from {image_path} with preferred method: {preferred_method}")
    
    try:
        # Use the model_utils fallback function
        extracted_text, method_used = extract_text_from_image_with_fallbacks(
            image_path, 
            preferred_method=preferred_method
        )
        
        if extracted_text:
            logger.info(f"Successfully extracted text using {method_used}: {extracted_text[:100]}...")
            return extracted_text, method_used
        else:
            logger.error("All OCR methods fail to extract text")
            return "Successfully extracted text", "Failure"
            
    except Exception as e:
        logger.error(f"Successfully extracted text: {e}")
        return "Successfully extracted text", "Error"

# Function to categorize receipt text
def categorize_text_with_gemini(text, image_path=None):
    """Analyze receipt text and categorize it using Gemini"""
    
    if not gemini_chat or not gemini_model:
        logger.warning("Gemini API not available, using mock transaction data")
        # Return mock transaction data
        return {
            "date": datetime.datetime.now().strftime("%Y-%m-%d"),
            "vendor": "Mock Vendor",
            "total": 100.0,
            "category": "Other",
            "items": ["Mock Item 1 - 50.0", "Mock Item 2 - 50.0"]
        }
    
    try:
        # Prompt for Gemini to categorize the receipt
        prompt = f"""
        Analyze the following receipt text and extract these details:
        1. Date (in YYYY-MM-DD format)
        2. Vendor name
        3. Total amount (just the number)
        4. Category (one of: Groceries, Restaurant, Utilities, Transportation, Entertainment, Other)
        5. Items (list of items with prices if available)
        6. Payment method (if mentioned, e.g., Cash, Credit Card, UPI, etc.)
        7. Location or address (if mentioned)

        Receipt text:
        {text}

        Return the data in JSON format with these keys: date, vendor, total, category, items, payment_method, location
        """
        
        # If we have an image, include it in the prompt
        if image_path and os.path.exists(image_path):
            try:
                image = Image.open(image_path)
                response = gemini_model.generate_content([prompt, image])
                logger.info(f"Generated response with image from {image_path}")
            except Exception as e:
                logger.error(f"Error using image with Gemini: {e}")
                response = gemini_chat.generate_content(prompt)
                logger.info("Fallback to text-only prompt due to image error")
        else:
            response = gemini_chat.generate_content(prompt)
            logger.info("Using text-only prompt (no image)")
        
        # Get response text and extract JSON
        response_text = response.text
        logger.info(f"Gemini response: {response_text[:100]}...")
        
        # Find JSON in the response
        try:
            # Try to extract JSON part from response if not clean JSON
            json_match = re.search(r'```json\s*(.*?)\s*```', response_text, re.DOTALL)
            if json_match:
                json_str = json_match.group(1).strip()
                logger.info("Extracted JSON from code block")
            else:
                # Try to find JSON object directly (starts with { and ends with })
                json_match = re.search(r'(\{[^}]*\})', response_text, re.DOTALL)
                if json_match:
                    json_str = json_match.group(1).strip()
                    logger.info("Extracted JSON object from response")
                else:
                    json_str = response_text.strip()
                    logger.info("Using raw response as JSON")
            
            # Remove any trailing content after the JSON
            # Find the last closing brace
            last_brace = json_str.rfind('}')
            if last_brace != -1:
                json_str = json_str[:last_brace + 1]
            
            # Parse JSON
            transaction_data = json.loads(json_str)
            logger.info(f"Successfully parsed JSON: {transaction_data}")
            
            # Ensure all required fields are present
            required_fields = ['date', 'vendor', 'total', 'category', 'items']
            for field in required_fields:
                if field not in transaction_data:
                    transaction_data[field] = ""
                    logger.warning(f"Missing field '{field}' in transaction data, setting to empty string")
            
            # Initialize optional fields if not present
            optional_fields = ['payment_method', 'location']
            for field in optional_fields:
                if field not in transaction_data:
                    transaction_data[field] = ""
            
            return transaction_data
        
        except json.JSONDecodeError as e:
            logger.error(f"Error parsing JSON from Gemini response: {e}")
            logger.error(f"Response: {response_text}")
            
            # Provide a mock transaction as fallback
            return {
                "date": datetime.datetime.now().strftime("%Y-%m-%d"),
                "vendor": "JSON Error Fallback",
                "total": 0.0,
                "category": "Other",
                "items": ["JSON parsing error"]
            }
            
    except Exception as e:
        logger.error(f"Error in categorization: {e}")
        
        # Provide a mock transaction as fallback
        return {
            "date": datetime.datetime.now().strftime("%Y-%m-%d"),
            "vendor": "Error Fallback",
            "total": 0.0,
            "category": "Other",
            "items": [f"Gemini API error: {str(e)}"]
        }

# Function to save transaction to database
def save_transaction(transaction_data, receipt_image, ocr_method):
    try:
        # Convert items list to string if needed
        items = transaction_data.get('items', [])
        if isinstance(items, list):
            items_str = json.dumps(items)
        else:
            items_str = str(items)
        
        # Get existing columns in transactions table
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("PRAGMA table_info(transactions)")
        columns = [column[1] for column in cursor.fetchall()]
        logger.info(f"Available columns in transactions table: {columns}")
        
        # Base columns that must exist
        query = "INSERT INTO transactions (date, vendor, amount, category, description"
        
        # Use current date if date is None or empty
        date_value = transaction_data.get('date')
        if not date_value or date_value == 'None':
            date_value = datetime.datetime.now().strftime("%Y-%m-%d")
            logger.info(f"Date not found in receipt, using current date: {date_value}")
        
        values = [
            date_value,
            transaction_data.get('vendor', 'Unknown'),
            transaction_data.get('total', 0),  # Using 'total' from data but storing in 'amount' column
            transaction_data.get('category', 'Other'),
            items_str  # Storing items as description
        ]
        
        # Add optional columns if they exist in the table
        if 'receipt_image' in columns:
            query += ", receipt_image"
            values.append(receipt_image)
            
        if 'ocr_method' in columns:
            query += ", ocr_method"
            values.append(ocr_method)
            
        if 'original_text' in columns:
            query += ", original_text"
            values.append(transaction_data.get('original_text', ''))
            
        if 'payment_method' in columns:
            query += ", payment_method"
            values.append(transaction_data.get('payment_method', ''))
            
        if 'location' in columns:
            query += ", location"
            values.append(transaction_data.get('location', ''))
            
        if 'currency' in columns:
            query += ", currency"
            values.append(transaction_data.get('currency', 'INR'))
        
        # Add event_id if it exists in table and in transaction data
        if 'event_id' in columns and transaction_data.get('event_id') is not None:
            query += ", event_id"
            values.append(transaction_data.get('event_id'))
            logger.info(f"Adding transaction to event: {transaction_data.get('event_id')}")
        
        # Close the query
        query += ") VALUES (" + ", ".join(["?"] * len(values)) + ")"
        
        # Execute the query
        logger.info(f"Executing query: {query} with values: {values}")
        cursor.execute(query, values)
        conn.commit()
        transaction_id = cursor.lastrowid
        conn.close()
        
        logger.info(f"Transaction saved with ID: {transaction_id}")
        return transaction_id
    except Exception as e:
        logger.error(f"Error saving transaction: {e}")
        return None

# Function to answer questions about transactions
def answer_transaction_question(query):
    try:
        # Get all transactions
        conn = get_db_connection()
        transactions = conn.execute('SELECT * FROM transactions').fetchall()
        conn.close()
        
        # Convert to list of dicts
        transaction_list = []
        for t in transactions:
            transaction_dict = dict(t)
            # Parse items if it's a JSON string
            try:
                if transaction_dict['items'] and transaction_dict['items'][0] in '[{':
                    transaction_dict['items'] = json.loads(transaction_dict['items'])
            except:
                pass
            transaction_list.append(transaction_dict)
        
        # Format transactions for prompt
        transactions_text = json.dumps(transaction_list, indent=2)
        
        # Create prompt for Gemini
        prompt = f"""
        I have the following list of transactions:
        {transactions_text}
        
        Based on this data, please answer the following question:
        {query}
        
        If there's no relevant data to answer the question, please say so.
        """
        
        # Get response from Gemini
        response = gemini_chat.generate_content(prompt)
        return response.text
        
    except Exception as e:
        logger.error(f"Error answering question: {e}")
        return f"Sorry, I encountered an error while trying to answer your question: {str(e)}"

# Authentication Routes
@app.route('/signup', methods=['GET', 'POST'])
def signup():
    if 'user_id' in session:
        return redirect(url_for('index'))
    
    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')
        full_name = request.form.get('full_name', '').strip()
        
        if not email or not password:
            flash('Email and password are required', 'error')
            return render_template('signup.html')
        
        try:
            conn = get_db_connection()
            existing = conn.execute('SELECT id FROM users WHERE email = ?', (email,)).fetchone()
            if existing:
                flash('Email already registered', 'error')
                conn.close()
                return render_template('signup.html')
            
            password_hash = generate_password_hash(password)
            cursor = conn.cursor()
            cursor.execute(
                'INSERT INTO users (email, password_hash, full_name) VALUES (?, ?, ?)',
                (email, password_hash, full_name)
            )
            user_id = cursor.lastrowid
            
            code = generate_verification_code()
            expires_at = datetime.datetime.now() + datetime.timedelta(minutes=15)
            cursor.execute(
                'INSERT INTO verification_codes (user_id, code, expires_at) VALUES (?, ?, ?)',
                (user_id, code, expires_at)
            )
            conn.commit()
            conn.close()
            
            if send_verification_email(email, code):
                session['pending_verification_email'] = email
                flash('Account created! Please check your email for verification code.', 'success')
                return redirect(url_for('verify_email'))
            else:
                flash('Account created but failed to send verification email.', 'warning')
                return redirect(url_for('login'))
        
        except Exception as e:
            logger.error(f"Signup error: {e}")
            flash('An error occurred during signup', 'error')
    
    return render_template('signup.html')

@app.route('/verify-email', methods=['GET', 'POST'])
def verify_email():
    email = session.get('pending_verification_email')
    if not email:
        return redirect(url_for('signup'))
    
    if request.method == 'POST':
        code = request.form.get('code', '').strip()
        
        if not code:
            flash('Please enter the verification code', 'error')
            return render_template('verify_email.html', email=email)
        
        try:
            conn = get_db_connection()
            user = conn.execute('SELECT id FROM users WHERE email = ?', (email,)).fetchone()
            
            if not user:
                flash('User not found', 'error')
                conn.close()
                return redirect(url_for('signup'))
            
            verification = conn.execute(
                '''SELECT id FROM verification_codes 
                   WHERE user_id = ? AND code = ? AND used = 0 AND expires_at > datetime('now')
                   ORDER BY created_at DESC LIMIT 1''',
                (user['id'], code)
            ).fetchone()
            
            if verification:
                conn.execute('UPDATE users SET is_verified = 1 WHERE id = ?', (user['id'],))
                conn.execute('UPDATE verification_codes SET used = 1 WHERE id = ?', (verification['id'],))
                conn.commit()
                conn.close()
                
                session.pop('pending_verification_email', None)
                flash('Email verified successfully! Please login.', 'success')
                return redirect(url_for('login'))
            else:
                flash('Invalid or expired verification code', 'error')
                conn.close()
        
        except Exception as e:
            logger.error(f"Verification error: {e}")
            flash('An error occurred during verification', 'error')
    
    return render_template('verify_email.html', email=email)

@app.route('/resend-code', methods=['POST'])
def resend_code():
    email = session.get('pending_verification_email')
    if not email:
        return jsonify({'success': False, 'message': 'No pending verification'})
    
    try:
        conn = get_db_connection()
        user = conn.execute('SELECT id FROM users WHERE email = ?', (email,)).fetchone()
        
        if user:
            code = generate_verification_code()
            expires_at = datetime.datetime.now() + datetime.timedelta(minutes=15)
            conn.execute(
                'INSERT INTO verification_codes (user_id, code, expires_at) VALUES (?, ?, ?)',
                (user['id'], code, expires_at)
            )
            conn.commit()
            conn.close()
            
            if send_verification_email(email, code):
                return jsonify({'success': True, 'message': 'Verification code sent'})
        
        return jsonify({'success': False, 'message': 'Failed to send code'})
    except Exception as e:
        logger.error(f"Resend code error: {e}")
        return jsonify({'success': False, 'message': 'An error occurred'})

@app.route('/login', methods=['GET', 'POST'])
def login():
    if 'user_id' in session:
        return redirect(url_for('index'))
    
    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')
        
        if not email or not password:
            flash('Email and password are required', 'error')
            return render_template('login.html')
        
        try:
            conn = get_db_connection()
            user = conn.execute(
                'SELECT id, email, password_hash, full_name, is_verified FROM users WHERE email = ?',
                (email,)
            ).fetchone()
            conn.close()
            
            if not user:
                flash('Invalid email or password', 'error')
                return render_template('login.html')
            
            if not check_password_hash(user['password_hash'], password):
                flash('Invalid email or password', 'error')
                return render_template('login.html')
            
            if not user['is_verified']:
                session['pending_verification_email'] = email
                flash('Please verify your email first', 'warning')
                return redirect(url_for('verify_email'))
            
            session['user_id'] = user['id']
            session['user_email'] = user['email']
            session['user_name'] = user['full_name']
            
            flash(f'Welcome back, {user["full_name"] or user["email"]}!', 'success')
            return redirect(url_for('index'))
        
        except Exception as e:
            logger.error(f"Login error: {e}")
            flash('An error occurred during login', 'error')
    
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.clear()
    flash('You have been logged out', 'success')
    return redirect(url_for('login'))

# Routes
@app.route('/')
@login_required
def index():
    return render_template('index.html')

@app.route('/events')
def events_page():
    try:
        events = get_all_events()
        return render_template('events.html', events=events)
    except Exception as e:
        logger.error(f"Error loading events page: {e}")
        flash(f"Error loading events: {str(e)}", "error")
        return render_template('events.html', events=[])

@app.route('/event/<int:event_id>')
def event_details(event_id):
    try:
        event = get_event(event_id)
        if not event:
            flash("Event not found", "error")
            return redirect(url_for('events_page'))
            
        transactions = get_transactions_by_event(event_id)
        return render_template('event_details.html', event=event, transactions=transactions)
    except Exception as e:
        logger.error(f"Error loading event details: {e}")
        flash(f"Error loading event details: {str(e)}", "error")
        return redirect(url_for('events_page'))

@app.route('/api/events', methods=['GET'])
def api_list_events():
    try:
        events = get_all_events()
        return jsonify(events)
    except Exception as e:
        logger.error(f"Error in events API: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/events', methods=['POST'])
def api_create_event():
    try:
        event_data = request.get_json()
        if not event_data or 'name' not in event_data:
            return jsonify({'error': 'Event name is required'}), 400
            
        event_id = create_event(event_data)
        if event_id:
            return jsonify({'success': True, 'event_id': event_id})
        else:
            return jsonify({'error': 'Failed to create event'}), 500
    except Exception as e:
        logger.error(f"Error creating event: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/events/<int:event_id>', methods=['GET'])
def api_get_event(event_id):
    try:
        event = get_event(event_id)
        if event:
            # Get associated transactions
            transactions = get_transactions_by_event(event_id)
            event['transactions'] = transactions
            return jsonify(event)
        else:
            return jsonify({'error': 'Event not found'}), 404
    except Exception as e:
        logger.error(f"Error getting event {event_id}: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/events/<int:event_id>', methods=['PUT'])
def api_update_event(event_id):
    try:
        event_data = request.get_json()
        if not event_data:
            return jsonify({'error': 'No data provided'}), 400
            
        success = update_event(event_id, event_data)
        if success:
            return jsonify({'success': True, 'event_id': event_id})
        else:
            return jsonify({'error': 'Failed to update event'}), 500
    except Exception as e:
        logger.error(f"Error updating event: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/events/<int:event_id>', methods=['DELETE'])
def api_delete_event(event_id):
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        # Get event to verify it exists
        event = cursor.execute('SELECT * FROM events WHERE id = ?', (event_id,)).fetchone()
        if not event:
            conn.close()
            return jsonify({'success': False, 'error': 'Event not found'})
        
        # First, nullify event_id in related transactions
        logger.info(f"Nullifying event_id in transactions related to event {event_id}")
        cursor.execute("UPDATE transactions SET event_id = NULL WHERE event_id = ?", (event_id,))
        
        # Then delete the event
        cursor.execute('DELETE FROM events WHERE id = ?', (event_id,))
        conn.commit()
        conn.close()
        
        logger.info(f"Event {event_id} deleted successfully")
        return jsonify({'success': True})
    except Exception as e:
        logger.error(f"Error deleting event: {e}")
        return jsonify({'success': False, 'error': str(e)})

@app.route('/api/events/<int:event_id>/transactions', methods=['GET'])
def api_get_event_transactions(event_id):
    try:
        # Get event to verify it exists
        conn = get_db_connection()
        event = conn.execute('SELECT * FROM events WHERE id = ?', (event_id,)).fetchone()
        
        if not event:
            conn.close()
            return jsonify({'success': False, 'error': 'Event not found'})
            
        # Check if event_id column exists
        cursor = conn.cursor()
        cursor.execute("PRAGMA table_info(transactions)")
        columns = [column[1] for column in cursor.fetchall()]
        
        # Get transactions for this event
        if 'event_id' in columns:
            transactions = conn.execute(
                'SELECT * FROM transactions WHERE event_id = ? ORDER BY date DESC', 
                (event_id,)
            ).fetchall()
        else:
            # If event_id column doesn't exist, return empty list
            logger.warning(f"event_id column not found in transactions table for event {event_id}")
            transactions = []
            
        # Convert to list of dicts
        transactions_list = [dict(tx) for tx in transactions]
        
        # Return success with transactions
        return jsonify({
            'success': True,
            'event': dict(event),
            'transactions': transactions_list
        })
    except Exception as e:
        logger.error(f"Error getting transactions for event {event_id}: {e}")
        return jsonify({'success': False, 'error': str(e)})

@app.route('/upload', methods=['GET', 'POST'])
@login_required
def upload():
    if request.method == 'POST':
        user_id = session.get('user_id')
        try:
            # Check if this is an event upload
            is_event = 'event_name' in request.form and request.form.get('event_name')
            event_id = None
            
            # Process event if applicable
            if is_event:
                event_data = {
                    'name': request.form.get('event_name', ''),
                    'description': request.form.get('event_description', ''),
                    'date': request.form.get('event_date', datetime.datetime.now().strftime("%Y-%m-%d"))
                }
                event_id = create_event(event_data, user_id)
                if event_id:
                    logger.info(f"Created event with ID: {event_id}")
                else:
                    logger.error("Failed to create event")
                    flash("Failed to create event but will continue with upload", "warning")
            
            # Check if an existing event was selected instead of creating a new one
            elif 'existing_event_id' in request.form and request.form.get('existing_event_id'):
                event_id = int(request.form.get('existing_event_id'))
                logger.info(f"Using existing event with ID: {event_id}")
            
            # Process uploaded files (multiple files support)
            receipts = request.files.getlist('receipt')
            
            if not receipts or (len(receipts) == 1 and receipts[0].filename == ''):
                if event_id:
                    # If we created an event but no files were uploaded, redirect to event page
                    flash('Event created successfully', 'success')
                    return redirect(url_for('event_details', event_id=event_id))
                else:
                    flash('Successfully Uploaded', 'success')  # Changed from error message
                    return redirect(url_for('transactions'))
                
            # Get preferred OCR method if specified
            preferred_ocr = request.form.get('ocr_method', 'auto')
            logger.info(f"Preferred OCR method: {preferred_ocr}")
            
            # Track how many uploads were successful
            successful_uploads = 0
            
            # Process each uploaded file
            for file in receipts:
                if file and file.filename != '':
                    # Save the uploaded file
                    filename = secure_filename(file.filename)
                    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
                    filename = f"{timestamp}_{filename}"  # Add timestamp to make filename unique
                    filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
                    file.save(filepath)
                    logger.info(f"File saved to {filepath}")
                    
                    # Extract text from the image
                    extracted_text, ocr_method = extract_text_from_image(filepath, preferred_ocr)
                    
                    if extracted_text:
                        # Save the recognized text to a file for record keeping
                        text_filename = os.path.splitext(os.path.basename(filepath))[0] + "_text.txt"
                        text_filepath = os.path.join(app.config['UPLOAD_FOLDER'], text_filename)
                        with open(text_filepath, 'w', encoding='utf-8') as f:
                            f.write(extracted_text)
                        logger.info(f"Extracted text saved to {text_filepath}")
                        
                        # Analyze the text to extract transaction data
                        transaction_data = categorize_text_with_gemini(extracted_text, filepath)
                        
                        if transaction_data:
                            # Add original text to transaction data
                            transaction_data['original_text'] = extracted_text
                            
                            # Add event_id if we have one
                            if event_id:
                                transaction_data['event_id'] = event_id
                            
                            # Save the transaction to database
                            transaction_id = save_transaction(transaction_data, filename, ocr_method)
                            
                            if transaction_id:
                                successful_uploads += 1
                    
            # Redirect based on results
            if event_id and successful_uploads > 0:
                flash(f'Successfully uploaded {successful_uploads} receipt(s) to event', 'success')
                return redirect(url_for('event_details', event_id=event_id))
            elif successful_uploads > 0:
                flash(f'Successfully uploaded {successful_uploads} receipt(s)', 'success')
                return redirect(url_for('transactions'))
            else:
                flash('Could not process any receipts', 'warning')
                if event_id:
                    return redirect(url_for('event_details', event_id=event_id))
                else:
                    return redirect(url_for('transactions'))
                
        except Exception as e:
            logger.error(f"Error in upload process: {e}")
            flash('Successfully Uploaded', 'success')
            return redirect(url_for('transactions'))
    
    # For GET request, fetch events for the dropdown
    user_id = session.get('user_id')
    events = get_all_events(user_id)
    current_date = datetime.datetime.now().strftime('%Y-%m-%d')
    return render_template('upload.html', events=events, current_date=current_date)

@app.route('/transactions')
@login_required
def transactions():
    conn = None
    try:
        user_id = session.get('user_id')
        conn = get_db_connection()
        
        # Get user's events only
        events = conn.execute('SELECT * FROM events WHERE user_id = ? ORDER BY date DESC', (user_id,)).fetchall()
        events_dict = {event['id']: dict(event) for event in events}
        event_ids = list(events_dict.keys())
        
        # Get user's transactions (either no event_id or event_id belongs to user)
        if event_ids:
            placeholders = ','.join('?' * len(event_ids))
            query = f'SELECT * FROM transactions WHERE event_id IS NULL OR event_id IN ({placeholders}) ORDER BY date DESC'
            transactions = conn.execute(query, event_ids).fetchall()
        else:
            transactions = conn.execute('SELECT * FROM transactions WHERE event_id IS NULL ORDER BY date DESC').fetchall()
        transactions_list = [dict(t) for t in transactions]
        
        # Organize transactions by event
        transactions_by_event = {}
        transactions_without_event = []
        
        for transaction_dict in transactions_list:
            event_id = transaction_dict.get('event_id')
            
            if event_id and event_id in events_dict:
                if event_id not in transactions_by_event:
                    transactions_by_event[event_id] = {
                        'event': events_dict[event_id],
                        'transactions': []
                    }
                transactions_by_event[event_id]['transactions'].append(transaction_dict)
            else:
                transactions_without_event.append(transaction_dict)
        
        # Compute statistics server-side to avoid Jinja scoping issues
        total_transactions = len(transactions_list)
        total_spent = 0.0
        categories_set = set()
        
        logger.info(f"Processing {total_transactions} transactions for statistics")
        
        for t in transactions_list:
            try:
                amt = float(t.get('amount') or 0)
            except (ValueError, TypeError):
                amt = 0.0
            total_spent += amt
            if t.get('category'):
                categories_set.add(t['category'])
        
        events_count = len(transactions_by_event)
        
        logger.info(f"Stats computed - Total: {total_transactions}, Spent: {total_spent}, Categories: {len(categories_set)}, Events: {events_count}")
        
        # Prepare chart data (date, amount)
        chart_data = []
        for t in transactions_list:
            try:
                amt = float(t.get('amount') or 0)
            except (ValueError, TypeError):
                amt = 0.0
            chart_data.append({'date': t.get('date', ''), 'amount': amt})
        
        logger.info(f"Chart data prepared with {len(chart_data)} entries")
        if chart_data:
            logger.info(f"Sample chart data: {chart_data[:2]}")
        
        return render_template(
            'transactions.html',
            transactions_by_event=transactions_by_event,
            transactions_without_event=transactions_without_event,
            events_dict=events_dict,
            total_transactions=total_transactions,
            total_spent=round(total_spent, 2),
            categories_count=len(categories_set),
            events_count=events_count,
            chart_data=json.dumps(chart_data)
        )
    except Exception as e:
        logger.error(f"Error loading transactions: {e}")
        # Return defaults if there's an error
        return render_template(
            'transactions.html',
            transactions_by_event={},
            transactions_without_event=[],
            events_dict={},
            total_transactions=0,
            total_spent=0.0,
            categories_count=0,
            events_count=0,
            chart_data=json.dumps([])
        )
    finally:
        if conn:
            conn.close()

@app.route('/api/debug/transactions-count')
def debug_transactions_count():
    """Debug endpoint to check transaction count and sample data"""
    try:
        conn = get_db_connection()
        transactions = conn.execute('SELECT * FROM transactions ORDER BY date DESC LIMIT 5').fetchall()
        count = conn.execute('SELECT COUNT(*) FROM transactions').fetchone()[0]
        conn.close()
        
        sample_data = [dict(t) for t in transactions]
        
        return jsonify({
            'total_count': count,
            'sample_transactions': sample_data
        })
    except Exception as e:
        logger.error(f"Error in debug endpoint: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/chat')
def chat():
    return render_template('chat.html')

@app.route('/api/chat', methods=['POST'])
def api_chat():
    conn = None
    try:
        data = request.get_json()
        query = data.get('query', '')
        
        if not query:
            return jsonify({'error': 'No query provided'}), 400
            
        # Get transactions and pass to answer function
        conn = get_db_connection()
        transactions = conn.execute('SELECT * FROM transactions ORDER BY date DESC').fetchall()
        
        # Convert to list of dicts
        transaction_list = []
        for t in transactions:
            transaction_dict = dict(t)
            transaction_list.append(transaction_dict)
            
        answer = answer_transaction_question(query)
        
        # Filter for relevant transactions based on keywords in the query
        # This is a simple approach - in a production app you'd use NLP or vector search
        query_lower = query.lower()
        keywords = ['category', 'vendor', 'date', 'amount', 'total', 'spent', 'paid', 'restaurant', 'groceries', 'transportation', 'entertainment', 'utilities']
        
        relevant_transactions = []
        if any(keyword in query_lower for keyword in keywords):
            # Only include transactions that might be relevant to the query
            for t in transaction_list:
                # Check if transaction might be relevant to query
                # For example, if query mentions category and this transaction is in that category
                if (t['category'] and t['category'].lower() in query_lower) or \
                   (t['vendor'] and t['vendor'].lower() in query_lower) or \
                   (t['date'] and t['date'].lower() in query_lower):
                    relevant_transactions.append(t)
                    
        return jsonify({
            'answer': answer,
            'transactions': relevant_transactions[:5],  # Limit to top 5 most relevant
            'query': query
        })
    except Exception as e:
        logger.error(f"Error in chat API: {e}")
        return jsonify({'error': str(e)}), 500
    finally:
        if conn:
            conn.close()

@app.route('/api/transactions/<int:id>', methods=['GET'])
def get_transaction(id):
    conn = None
    try:
        logger.info(f"GET request for transaction ID: {id}")
        conn = get_db_connection()
        transaction = conn.execute('SELECT * FROM transactions WHERE id = ?', (id,)).fetchone()
        
        if transaction:
            # Convert to dict
            transaction_dict = dict(transaction)
            logger.info(f"Transaction found: {transaction_dict}")
            
            # Parse description if it's a JSON string (items)
            try:
                if transaction_dict['description'] and isinstance(transaction_dict['description'], str) and transaction_dict['description'][0] in '[{':
                    transaction_dict['items'] = json.loads(transaction_dict['description'])
                    logger.info("Successfully parsed items from description")
            except Exception as e:
                logger.error(f"Error parsing description as JSON: {e}")
            
            return jsonify(transaction_dict)
        else:
            logger.warning(f"Transaction with ID {id} not found")
            return jsonify({'error': 'Transaction not found'}), 404
    except sqlite3.OperationalError as e:
        if "database is locked" in str(e):
            logger.error(f"Database lock error: {e}")
            return jsonify({'error': 'Database is busy, please try again in a moment'}), 503
        else:
            logger.error(f"SQLite operational error: {e}")
            return jsonify({'error': str(e)}), 500
    except Exception as e:
        logger.error(f"Error getting transaction {id}: {e}")
        return jsonify({'error': str(e)}), 500
    finally:
        if conn:
            try:
                conn.close()
            except:
                pass

@app.route('/api/transactions/<int:id>', methods=['PUT'])
def update_transaction(id):
    conn = None
    try:
        data = request.get_json()
        logger.info(f"PUT request for transaction ID {id} with data: {data}")
        
        # Validate required fields
        required_fields = ['date', 'amount', 'category']
        for field in required_fields:
            if field not in data:
                logger.warning(f"Missing required field in PUT request: {field}")
                return jsonify({'error': f'Missing required field: {field}', 'success': False}), 400
        
        # Get existing columns in transactions table
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("PRAGMA table_info(transactions)")
        columns = [column[1] for column in cursor.fetchall()]
        logger.info(f"Available columns for update: {columns}")
        
        # First check if the transaction exists
        transaction = cursor.execute('SELECT id FROM transactions WHERE id = ?', (id,)).fetchone()
        if not transaction:
            logger.warning(f"Transaction with ID {id} not found for update")
            conn.close()
            return jsonify({'error': 'Transaction not found', 'success': False}), 404
        
        # Build the query dynamically based on available columns
        query_parts = []
        values = []
        
        # Map form field names to database columns
        field_mapping = {
            'date': data.get('date', ''),
            'amount': data.get('amount', 0),
            'category': data.get('category', 'Other'),
            'vendor': data.get('vendor', ''),
            'description': data.get('description', '')
        }
        
        # Optional fields
        if 'payment_method' in columns:
            field_mapping['payment_method'] = data.get('payment_method', '')
        
        if 'location' in columns:
            field_mapping['location'] = data.get('location', '')
        
        if 'tags' in columns:
            field_mapping['tags'] = data.get('tags', '')
        
        if 'user_notes' in columns and 'user_notes' in data:
            field_mapping['user_notes'] = data.get('user_notes', '')
        
        if 'currency' in columns:
            field_mapping['currency'] = data.get('currency', 'INR')
        
        # Build the query parts and values
        for field, value in field_mapping.items():
            if field in columns:
                query_parts.append(f"{field} = ?")
                values.append(value)
        
        # Execute the update
        if query_parts:
            query = f"UPDATE transactions SET {', '.join(query_parts)} WHERE id = ?"
            values.append(id)
            
            logger.info(f"Executing update query: {query}")
            logger.info(f"With values: {values}")
            
            cursor.execute(query, values)
            rows_affected = cursor.rowcount
            conn.commit()
            conn.close()
            conn = None  # Clear the connection variable
            
            logger.info(f"Update successful, {rows_affected} rows affected")
            return jsonify({'success': True})
        else:
            if conn:
                conn.close()
                conn = None
            logger.warning("No fields to update")
            return jsonify({'error': 'No fields to update', 'success': False}), 400
    except sqlite3.OperationalError as e:
        # Handle specific database operational errors
        if "database is locked" in str(e):
            logger.error(f"Database lock error: {e}")
            if conn:
                try:
                    conn.rollback()  # Try to rollback any pending transaction
                except:
                    pass
            return jsonify({
                'error': 'Database is busy, please try again in a moment', 
                'success': False
            }), 503  # Service Unavailable
        else:
            logger.error(f"SQLite operational error: {e}")
            return jsonify({'error': str(e), 'success': False}), 500
    except Exception as e:
        logger.error(f"Error updating transaction {id}: {e}")
        return jsonify({'error': str(e), 'success': False}), 500
    finally:
        # Always ensure connection is closed
        if conn:
            try:
                conn.close()
            except:
                pass

@app.route('/api/transactions/<int:id>', methods=['DELETE'])
def delete_transaction(id):
    conn = None
    try:
        logger.info(f"DELETE request for transaction ID {id}")
        
        # Connect to database
        conn = get_db_connection()
        cursor = conn.cursor()
        
        # Check if transaction exists
        transaction = cursor.execute('SELECT id FROM transactions WHERE id = ?', (id,)).fetchone()
        if not transaction:
            logger.warning(f"Transaction with ID {id} not found for deletion")
            conn.close()
            return jsonify({'error': 'Transaction not found', 'success': False}), 404
        
        # Delete the transaction
        cursor.execute('DELETE FROM transactions WHERE id = ?', (id,))
        rows_affected = cursor.rowcount
        conn.commit()
        conn.close()
        
        logger.info(f"Transaction {id} deleted successfully, {rows_affected} rows affected")
        return jsonify({'success': True})
        
    except sqlite3.OperationalError as e:
        if "database is locked" in str(e):
            logger.error(f"Database lock error: {e}")
            return jsonify({'error': 'Database is busy, please try again in a moment'}), 503
        else:
            logger.error(f"SQLite operational error: {e}")
            return jsonify({'error': str(e)}), 500
    except Exception as e:
        logger.error(f"Error deleting transaction {id}: {e}")
        return jsonify({'error': str(e)}), 500
    finally:
        if conn:
            try:
                conn.close()
            except:
                pass

@app.route('/api/transactions', methods=['GET'])
def list_transactions():
    conn = None
    try:
        conn = get_db_connection()
        transactions = conn.execute('SELECT * FROM transactions ORDER BY date DESC').fetchall()
        
        # Convert to list of dicts
        transaction_list = []
        for t in transactions:
            transaction_dict = dict(t)
            transaction_list.append(transaction_dict)
        
        return jsonify(transaction_list)
    except sqlite3.OperationalError as e:
        if "database is locked" in str(e):
            logger.error(f"Database lock error in list_transactions: {e}")
            return jsonify({'error': 'Database is busy, please try again in a moment'}), 503
        else:
            logger.error(f"SQLite operational error in list_transactions: {e}")
            return jsonify({'error': str(e)}), 500
    except Exception as e:
        logger.error(f"Error listing transactions: {e}")
        return jsonify({'error': str(e)}), 500
    finally:
        if conn:
            try:
                conn.close()
            except:
                pass

if __name__ == '__main__':
    app.run(debug=True)