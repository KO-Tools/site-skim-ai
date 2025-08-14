import os
import logging
from flask import Flask, render_template, request, jsonify, session
import uuid

# Configure logging
logging.basicConfig(level=logging.DEBUG)

# Create Flask app
app = Flask(__name__)
app.secret_key = os.environ.get("SESSION_SECRET", "siteskimai-dev-secret")

# Enable CORS (useful for local development or non-proxied requests)
try:
    from flask_cors import CORS
    CORS(app, resources={r"/*": {"origins": "*"}})
except Exception:
    pass

# Handle proxy pass to ensure proper URLs
from werkzeug.middleware.proxy_fix import ProxyFix
app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)

# Store extraction tasks in memory (in production, use a proper database)
extraction_tasks = {}

# Import crawler module
from crawler import extract_content, get_extraction_progress

@app.route('/health')
def health():
    return jsonify({"status": "ok"}), 200


@app.route('/')
def index():
    """Render the main application page."""
    # Generate a unique session ID if not already present
    if 'session_id' not in session:
        session['session_id'] = str(uuid.uuid4())
    
    return render_template('index.html')

@app.route('/scrape', methods=['POST'])
def scrape():
    """Process website scraping requests."""
    try:
        # Get JSON data from request
        data = request.get_json()
        
        if not data:
            return jsonify({'success': False, 'error': 'No data provided'}), 400
        
        # Extract parameters from request
        url = data.get('url')
        output_format = data.get('format', 'markdown')
        include_text = data.get('includeText', True)
        include_headers = data.get('includeHeaders', True)
        include_images = data.get('includeImages', False)
        follow_links = data.get('followLinks', False)
        clean_formatting = data.get('cleanFormatting', True)
        extract_metadata = data.get('extractMetadata', False)
        
        # Validate URL
        if not url:
            return jsonify({'success': False, 'error': 'URL is required'}), 400
        
        # Get session ID
        session_id = session.get('session_id', str(uuid.uuid4()))
        
        # Start extraction in a background thread
        task_id = extract_content(
            url=url,
            output_format=output_format,
            include_text=include_text,
            include_headers=include_headers,
            include_images=include_images,
            follow_links=follow_links,
            clean_formatting=clean_formatting,
            extract_metadata=extract_metadata,
            session_id=session_id
        )
        
        # Store task ID in session
        session['task_id'] = task_id
        
        return jsonify({
            'success': True,
            'taskId': task_id,
            'message': 'Extraction started successfully'
        })
        
    except Exception as e:
        logging.error(f"Extraction error: {str(e)}")
        return jsonify({
            'success': False,
            'error': f'An error occurred during extraction: {str(e)}'
        }), 500

@app.route('/progress', methods=['GET'])
def progress():
    """Get the current progress of an extraction task."""
    task_id = request.args.get('taskId') or session.get('task_id')
    
    if not task_id:
        return jsonify({
            'success': False,
            'error': 'No task ID provided'
        }), 400
    
    # Get progress information
    try:
        progress_info = get_extraction_progress(task_id)
        
        if not progress_info:
            return jsonify({
                'success': False,
                'error': 'Task not found or completed'
            }), 404
        
        # Add rate limiting status for better user experience
        friendly_message = None
        if progress_info.get('status') == 'error':
            error_str = str(progress_info.get('error', '')).lower()
            if 'rate limit' in error_str or '429' in error_str or 'too many' in error_str:
                friendly_message = "The website is limiting our requests. We'll continue at a slower pace."
                # Also mark as running instead of error so client continues polling
                progress_info['status'] = 'running'
        
        return jsonify({
            'success': True,
            'current': progress_info.get('current', 0),
            'total': progress_info.get('total', 0),
            'status': progress_info.get('status', 'unknown'),
            'message': friendly_message,
            'result': progress_info.get('result', None) if progress_info.get('status') == 'completed' else None
        })
    except Exception as e:
        logging.error(f"Error fetching progress for task {task_id}: {str(e)}")
        # Return a safe response to prevent frontend errors
        return jsonify({
            'success': True,
            'current': 0,
            'total': 1,
            'status': 'running',
            'message': 'Processing your request...'
        })

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=True)
