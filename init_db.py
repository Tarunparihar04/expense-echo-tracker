import sqlite3
import os
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Database path
db_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'receipts.db')

# Delete existing database if it exists
if os.path.exists(db_path):
    os.remove(db_path)
    print(f"Removed existing database at {db_path}")

# Create database connection
conn = sqlite3.connect(db_path)
cursor = conn.cursor()

# Create transactions table
cursor.execute('''
CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL,
    amount REAL NOT NULL,
    category TEXT NOT NULL,
    description TEXT,
    vendor TEXT,
    receipt_image TEXT,
    original_text TEXT,       -- Original OCR text extracted from receipt
    translated_text TEXT,     -- Translated text (if original is in Hindi)
    currency TEXT DEFAULT 'INR',
    payment_method TEXT,
    is_expense BOOLEAN DEFAULT 1,
    tags TEXT,                -- Comma-separated tags for filtering
    location TEXT,
    user_notes TEXT,
    ocr_method TEXT,          -- Method used to extract text (PARSeq, TrOCR, Google Vision)
    event_id INTEGER,         -- Reference to events table (new)
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (event_id) REFERENCES events (id)
)
''')

# Create events table (new)
cursor.execute('''
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,       -- Event name
    description TEXT,         -- Event description
    date TEXT,                -- Event date
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
)
''')

# Create conversations table for storing chat history
cursor.execute('''
CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_message TEXT NOT NULL,
    assistant_response TEXT NOT NULL,
    related_transaction_ids TEXT,  -- Comma-separated IDs of related transactions
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
)
''')

# Create full-text search index for better searching
cursor.execute('''
CREATE VIRTUAL TABLE IF NOT EXISTS transactions_fts USING fts5(
    content='transactions',
    description, vendor, original_text, translated_text, tags, user_notes,
    tokenize='unicode61'
)
''')

# Create trigger to update FTS index when transactions are inserted
cursor.execute('''
CREATE TRIGGER IF NOT EXISTS transactions_ai AFTER INSERT ON transactions BEGIN
    INSERT INTO transactions_fts(rowid, description, vendor, original_text, translated_text, tags, user_notes)
    VALUES (new.id, new.description, new.vendor, new.original_text, new.translated_text, new.tags, new.user_notes);
END;
''')

# Create trigger to update FTS index when transactions are updated
cursor.execute('''
CREATE TRIGGER IF NOT EXISTS transactions_au AFTER UPDATE ON transactions BEGIN
    INSERT INTO transactions_fts(transactions_fts, rowid, description, vendor, original_text, translated_text, tags, user_notes)
    VALUES ('delete', old.id, old.description, old.vendor, old.original_text, old.translated_text, old.tags, old.user_notes);
    INSERT INTO transactions_fts(rowid, description, vendor, original_text, translated_text, tags, user_notes)
    VALUES (new.id, new.description, new.vendor, new.original_text, new.translated_text, new.tags, new.user_notes);
END;
''')

# Create trigger to update FTS index when transactions are deleted
cursor.execute('''
CREATE TRIGGER IF NOT EXISTS transactions_ad AFTER DELETE ON transactions BEGIN
    INSERT INTO transactions_fts(transactions_fts, rowid, description, vendor, original_text, translated_text, tags, user_notes)
    VALUES ('delete', old.id, old.description, old.vendor, old.original_text, old.translated_text, old.tags, old.user_notes);
END;
''')

# Commit changes and close connection
conn.commit()
conn.close()

print(f"Database recreated and initialized at {db_path}")