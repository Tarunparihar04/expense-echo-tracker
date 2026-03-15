# Receipt OCR and Transaction Management Web Application

This web application allows users to upload images of receipts, extracts text using a custom fine-tuned TrOCR model specifically trained for receipt scanning, categorizes transaction details using Gemini API, stores the data in a SQLite database, and provides a chat interface for querying past transactions.

## Custom Fine-Tuned TrOCR Model

This application uses a custom fine-tuned TrOCR model specifically trained for receipt scanning. The model is designed to accurately extract text from receipts in various formats and layouts. The model is stored locally in the `models` directory, which provides several advantages:

- Better recognition of receipt-specific text formats
- Improved handling of currency symbols and numbers
- Enhanced accuracy for vendor names and product descriptions
- Better tolerance for skewed or poorly lit receipt images

To initialize or update the model, run:

```bash
python init_model.py
```

## Features

- **Receipt Upload and Processing**: Upload receipt images and extract text using TrOCR
- **Text Categorization**: Process extracted text with Gemini API to categorize transaction details
- **Database Integration**: Store transaction data in SQLite database
- **Chat/Search Interface**: Query past transactions using natural language

## Project Structure

```
.
├── app.py                  # Main Flask application
├── config.py              # Configuration settings
├── requirements.txt       # Project dependencies
├── static/                # Static files (CSS, JS, etc.)
├── templates/             # HTML templates
├── models/                # Database models
├── services/              # Business logic services
│   ├── ocr_service.py     # TrOCR integration
│   ├── gemini_service.py  # Gemini API integration
│   └── db_service.py      # Database operations
└── utils/                 # Utility functions
```

## Setup Instructions

1. Clone the repository
2. Install dependencies:
   ```
   pip install -r requirements.txt
   ```
3. Set up environment variables:
   - Create a `.env` file with your API keys:
     ```
     GEMINI_API_KEY=your_gemini_api_key
     ```
4. Initialize the database:
   ```
   python init_db.py
   ```
5. Run the application:
   ```
   python app.py
   ```
6. Access the application at `http://localhost:5000`

## Dependencies

- Flask: Web framework
- SQLite: Database
- Transformers: For TrOCR model
- google-generativeai: Gemini API client
- Pillow: Image processing
- python-dotenv: Environment variable management

## API Endpoints

- `POST /upload`: Upload receipt image
- `GET /transactions`: Get all transactions
- `POST /chat`: Process chat/search queries

## License

MIT