import threading
import uuid
import time
import logging
import re
from bs4 import BeautifulSoup
import requests
from requests.adapters import HTTPAdapter
from urllib3.util import Retry
import json
import csv
from io import StringIO
import urllib.parse
import trafilatura
from concurrent.futures import ThreadPoolExecutor
from functools import partial

# Configure logging
logging.basicConfig(level=logging.INFO)

# Store extraction tasks
extraction_tasks = {}

def extract_content(url, output_format='markdown', include_text=True, include_headers=True, 
                   include_images=False, follow_links=False, clean_formatting=True, 
                   extract_metadata=False, session_id=None):
    """
    Start a content extraction task in a background thread.
    
    Args:
        url (str): URL to extract content from
        output_format (str): Output format ('markdown', 'json', or 'csv')
        include_text (bool): Whether to include text content
        include_headers (bool): Whether to include headers
        include_images (bool): Whether to include images
        follow_links (bool): Whether to follow links
        clean_formatting (bool): Whether to clean formatting
        extract_metadata (bool): Whether to extract metadata
        session_id (str): Session ID for tracking
        
    Returns:
        str: Task ID for tracking progress
    """
    # Generate a task ID
    task_id = str(uuid.uuid4())
    
    # Initialize progress tracking
    extraction_tasks[task_id] = {
        'current': 0,
        'total': 1,  # Start with 1, will be updated as we discover pages
        'status': 'starting',
        'result': None,
        'session_id': session_id
    }
    
    # Start extraction in a background thread
    thread = threading.Thread(
        target=_extract_content_thread,
        args=(task_id, url, output_format, include_text, include_headers, include_images,
              follow_links, clean_formatting, extract_metadata)
    )
    thread.daemon = True
    thread.start()
    
    return task_id

def _extract_content_thread(task_id, url, output_format, include_text, include_headers, 
                          include_images, follow_links, clean_formatting, extract_metadata):
    """
    Thread function for content extraction.
    """
    try:
        # Update status
        extraction_tasks[task_id]['status'] = 'crawling'
        
        # Parse the base URL
        parsed_url = urllib.parse.urlparse(url)
        base_url = f"{parsed_url.scheme}://{parsed_url.netloc}"
        
        # Initialize crawling variables
        visited_urls = set()
        to_visit = [url]
        page_contents = []
        max_pages = 350  # Maximum number of pages to crawl
        
        # Update total pages if we're not following links
        if not follow_links:
            extraction_tasks[task_id]['total'] = 1
            
def create_session():
    """
    Create a requests session with retries and connection pooling
    """
    session = requests.Session()
    
    # Configure retries
    retries = Retry(
        total=3,
        backoff_factor=0.3,
        status_forcelist=[500, 502, 503, 504],
        allowed_methods=frozenset(['GET', 'HEAD'])
    )
    
    # Use connection pooling
    adapter = HTTPAdapter(pool_connections=20, pool_maxsize=20, max_retries=retries)
    session.mount('http://', adapter)
    session.mount('https://', adapter)
    
    # Set default headers to mimic a browser
    session.headers.update({
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.5',
    })
    
    return session

        page_contents = []
        max_pages = 350  # Maximum number of pages to crawl
        
        # Update total pages if we're not following links
        if not follow_links:
            extraction_tasks[task_id]['total'] = 1
        
        # Process a single URL
        def process_url(current_url, base_url, visited_urls, task_id):
            result = {
                'url': current_url,
                'content': None,
                'metadata': {},
                'new_links': []
            }
            
            # Skip if already visited (double-check in case of race conditions)
            if current_url in visited_urls:
                return None
                
            try:
                # Fetch the page content
                if clean_formatting:
                    # Use trafilatura for cleaner extraction with optimized settings
                    downloaded = trafilatura.fetch_url(current_url, timeout=5)
                    if downloaded:
                        content = trafilatura.extract(
                            downloaded, 
                            include_links=True, 
                            include_images=include_images,
                            output_format='txt' if output_format == 'csv' else 'xml',  # Use simpler format for CSV output
                            favor_precision=True,  # Faster extraction
                            include_comments=False,  # Skip comments for speed
                            include_tables=False if not include_text else True
                        )
                        # Only create soup if needed for link following or metadata
                        if follow_links or extract_metadata:
                            soup = BeautifulSoup(downloaded, 'lxml')
                        else:
                            soup = None
                    else:
                        logging.warning(f"Failed to download {current_url}")
                        return None
                else:
                    # Use requests with connection pooling
                    session = create_session()
                    response = session.get(current_url, timeout=5)  # Reduced timeout
                    response.raise_for_status()
                    soup = BeautifulSoup(response.content, 'lxml')
                    content = extract_content_from_soup(soup, include_text, include_headers, include_images)
                
                # Extract metadata if requested
                if extract_metadata:
                    result['metadata'] = extract_metadata_from_soup(soup)
                
                result['content'] = content
                
                # If following links, find links to other pages on the same domain
                if follow_links:
                    result['new_links'] = find_links(soup, base_url, current_url)
                
                return result
                
            except Exception as e:
                logging.error(f"Error processing {current_url}: {str(e)}")
                return None
        
        # Create a thread pool
        max_workers = min(20, max_pages)  # Limit concurrent workers
        
        # Start crawling with parallel processing
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            batch_size = 10  # Process URLs in batches
            
            while to_visit and len(visited_urls) < max_pages:
                # Get the next batch of URLs to visit
                current_batch = []
                for _ in range(min(batch_size, len(to_visit))):
                    if to_visit:
                        url = to_visit.pop(0)
                        if url not in visited_urls:
                            current_batch.append(url)
                            visited_urls.add(url)  # Mark as visited before processing
                
                if not current_batch:
                    continue
                
                # Update progress
                extraction_tasks[task_id]['current'] = len(visited_urls)
                
                # Process the batch in parallel
                process_func = partial(process_url, base_url=base_url, visited_urls=visited_urls, task_id=task_id)
                results = list(executor.map(process_func, current_batch))
                
                # Process results
                for result in results:
                    if result:
                        # Add content to page_contents
                        page_data = {
                            'url': result['url'],
                            'content': result['content'],
                            'metadata': result['metadata']
                        }
                        page_contents.append(page_data)
                        
                        # Add new links to to_visit
                        for link in result['new_links']:
                            if link not in visited_urls and link not in to_visit:
                                to_visit.append(link)
                
                # Update total pages
                extraction_tasks[task_id]['total'] = min(len(visited_urls) + len(to_visit), max_pages)
        
        # Format the result
        if output_format == 'json':
            result = format_as_json(page_contents)
        elif output_format == 'csv':
            result = format_as_csv(page_contents)
        else:  # Default to markdown
            result = format_as_markdown(page_contents)
        
        # Update task status
        extraction_tasks[task_id]['status'] = 'completed'
        extraction_tasks[task_id]['result'] = result
        
    except Exception as e:
        logging.error(f"Extraction error: {str(e)}")
        extraction_tasks[task_id]['status'] = 'error'
        extraction_tasks[task_id]['error'] = str(e)

def extract_content_from_soup(soup, include_text, include_headers, include_images):
    """
    Extract content from a BeautifulSoup object with optimized selectors.
    """
    content = []
    
    # Use CSS selectors for better performance
    
    # Extract headers if requested
    if include_headers:
        # Get all headers in one query
        all_headers = soup.select('h1, h2, h3, h4, h5, h6')
        for header in all_headers:
            # Determine header level from tag name
            level = int(header.name[1])
            content.append({
                'type': 'header',
                'level': level,
                'text': header.get_text(strip=True)
            })
    
    # Extract text if requested
    if include_text:
        # Get paragraphs
        paragraphs = soup.select('p')
        for p in paragraphs:
            text = p.get_text(strip=True)
            if text:  # Only add non-empty paragraphs
                content.append({
                    'type': 'text',
                    'text': text
                })
        
        # Extract lists - get all at once
        lists = soup.select('ul, ol')
        for lst in lists:
            items = lst.select('li')
            list_items = [item.get_text(strip=True) for item in items if item.get_text(strip=True)]
            if list_items:  # Only add non-empty lists
                content.append({
                    'type': 'list',
                    'items': list_items,
                    'ordered': lst.name == 'ol'
                })
    
    # Extract images if requested
    if include_images:
        images = soup.select('img[src]')  # Only get images with src attribute
        for img in images:
            src = img.get('src', '')
            alt = img.get('alt', '')
            
            # Skip empty or data URIs
            if not src or src.startswith('data:'):
                continue
                
            content.append({
                'type': 'image',
                'src': src,
                'alt': alt
            })
    
    return content

def extract_metadata_from_soup(soup):
    """
    Extract metadata from a BeautifulSoup object.
    """
    metadata = {}
    
    # Extract title
    title_tag = soup.find('title')
    if title_tag:
        metadata['title'] = title_tag.get_text().strip()
    
    # Extract meta description
    description_tag = soup.find('meta', {'name': 'description'})
    if description_tag:
        metadata['description'] = description_tag.get('content', '')
    
    # Extract meta keywords
    keywords_tag = soup.find('meta', {'name': 'keywords'})
    if keywords_tag:
        metadata['keywords'] = keywords_tag.get('content', '')
    
    # Extract canonical URL
    canonical_tag = soup.find('link', {'rel': 'canonical'})
    if canonical_tag:
        metadata['canonical_url'] = canonical_tag.get('href', '')
    
    return metadata

def find_links(soup, base_url, current_url):
    """
    Find links to other pages on the same domain with domain-specific limits.
    """
    from collections import defaultdict
    links = []
    
    # Track links per path to avoid crawling too many pages in the same section
    domain_paths = defaultdict(int)
    max_per_path = 10  # Maximum pages to crawl per path
    
    # Use CSS selector for better performance
    for a_tag in soup.select('a[href]'):
        href = a_tag.get('href', '')
        
        # Skip empty links, anchors, javascript, mailto, etc.
        if not href or href.startswith('#') or href.startswith('javascript:') or href.startswith('mailto:'):
            continue
        
        # Skip file downloads
        if any(href.lower().endswith(ext) for ext in ['.pdf', '.doc', '.docx', '.xls', '.xlsx', '.zip', '.rar']):
            continue
            
        # Resolve relative URLs
        if not href.startswith('http'):
            if href.startswith('/'):
                href = f"{base_url}{href}"
            else:
                href = f"{current_url}/{href}"
        
        # Check if the link is on the same domain
        parsed_href = urllib.parse.urlparse(href)
        if parsed_href.netloc == urllib.parse.urlparse(base_url).netloc:
            # Remove fragments and query parameters for better deduplication
            clean_href = href.split('#')[0].split('?')[0]
            if not clean_href:
                continue
                
            # Get the path and apply limiting
            path_parts = parsed_href.path.strip('/').split('/')
            base_path = path_parts[0] if path_parts else ''
            
            # Skip if we already have enough pages from this path
            if domain_paths[base_path] >= max_per_path:
                continue
                
            domain_paths[base_path] += 1
            links.append(clean_href)
    
    # Prioritize shorter URLs as they're often more important
    return sorted(links, key=len)[:50]  # Limit to 50 links per page

def format_as_markdown(page_contents):
    """
    Format page contents as Markdown.
    """
    markdown = []
    
    for page in page_contents:
        # Add page URL as a header
        markdown.append(f"# [{page['url']}]({page['url']})\n")
        
        # Add metadata if available
        if page['metadata']:
            markdown.append("## Metadata\n")
            for key, value in page['metadata'].items():
                markdown.append(f"**{key}**: {value}\n")
            markdown.append("\n")
        
        # Add content
        markdown.append("## Content\n")
        
        if isinstance(page['content'], str):
            # If content is already a string (from trafilatura), add it directly
            markdown.append(page['content'])
        else:
            # Process structured content
            for item in page['content']:
                item_type = item.get('type')
                
                if item_type == 'header':
                    level = item.get('level', 1)
                    text = item.get('text', '')
                    markdown.append(f"{'#' * level} {text}\n\n")
                
                elif item_type == 'text':
                    text = item.get('text', '')
                    markdown.append(f"{text}\n\n")
                
                elif item_type == 'list':
                    items = item.get('items', [])
                    ordered = item.get('ordered', False)
                    
                    for i, list_item in enumerate(items):
                        if ordered:
                            markdown.append(f"{i+1}. {list_item}\n")
                        else:
                            markdown.append(f"* {list_item}\n")
                    
                    markdown.append("\n")
                
                elif item_type == 'image':
                    src = item.get('src', '')
                    alt = item.get('alt', '')
                    markdown.append(f"![{alt}]({src})\n\n")
        
        markdown.append("\n---\n\n")
    
    return "".join(markdown)

def format_as_json(page_contents):
    """
    Format page contents as JSON.
    """
    return json.dumps(page_contents, indent=2)

def format_as_csv(page_contents):
    """
    Format page contents as CSV.
    This is a simplified conversion that flattens the structure.
    """
    output = StringIO()
    csv_writer = csv.writer(output)
    
    # Write header row
    csv_writer.writerow(['URL', 'Title', 'Content'])
    
    # Write data rows
    for page in page_contents:
        url = page['url']
        title = page['metadata'].get('title', '') if page['metadata'] else ''
        
        # Combine all content into a single text
        if isinstance(page['content'], str):
            content = page['content']
        else:
            content_parts = []
            for item in page['content']:
                item_type = item.get('type')
                
                if item_type == 'header':
                    content_parts.append(item.get('text', ''))
                elif item_type == 'text':
                    content_parts.append(item.get('text', ''))
                elif item_type == 'list':
                    items = item.get('items', [])
                    content_parts.append(", ".join(items))
            
            content = " ".join(content_parts)
        
        csv_writer.writerow([url, title, content])
    
    return output.getvalue()

def get_extraction_progress(task_id):
    """
    Get the progress of an extraction task.
    
    Args:
        task_id (str): Task ID
        
    Returns:
        dict: Progress information
    """
    return extraction_tasks.get(task_id)
