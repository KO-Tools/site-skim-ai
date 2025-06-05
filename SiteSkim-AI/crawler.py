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
import lxml.html
import lxml.etree as etree
from collections import defaultdict
import random

# Configure logging
logging.basicConfig(level=logging.INFO)

# Store extraction tasks
extraction_tasks = {}

# Rate limiting by domain
domain_request_times = defaultdict(list)
domain_request_rates = {}  # Stores requests per minute for each domain
domain_backoff_time = {}   # Stores exponential backoff times for domains that return 429s

# Global parser settings
PARSER = 'lxml'  # Faster HTML parser
MAX_DOMAIN_REQUESTS_PER_MINUTE = 30  # Increased default rate limit for better performance
MIN_REQUEST_INTERVAL = 0.5  # Reduced minimum seconds between requests to the same domain

# Special rate limits for known restrictive domains (less conservative)
DOMAIN_SPECIFIC_RATE_LIMITS = {
    'kindoasis.com': 3,      # Increased from 1 - still conservative but faster
    'shopify.com': 10,       # Increased from 5 - better performance
    'wixsite.com': 8,        # Increased from 3 - better performance
    'squarespace.com': 10    # Increased from 5 - better performance
}

# Performance tracking
domain_response_times = defaultdict(list)
domain_error_counts = defaultdict(int)

def extract_content(url, output_format='markdown', include_text=True, include_headers=True, 
                   include_images=False, follow_links=False, clean_formatting=True, 
                   extract_metadata=False, session_id=None, css_selector=None, xpath=None):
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
        css_selector (str): Optional CSS selector for targeted extraction
        xpath (str): Optional XPath expression for targeted extraction
        
    Returns:
        str: Task ID for tracking progress
    """
    try:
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
                  follow_links, clean_formatting, extract_metadata, css_selector, xpath)
        )
        thread.daemon = True
        thread.start()
        
        return task_id
    except Exception as e:
        logging.error(f"Error starting extraction: {str(e)}")
        raise

def create_session():
    """
    Create a requests session with retries and connection pooling
    """
    session = requests.Session()
    
    # Configure retries with exponential backoff
    retries = Retry(
        total=2,  # Reduced from 3 for faster failure
        backoff_factor=0.3,  # Reduced for faster retries
        status_forcelist=[429, 500, 502, 503, 504],  # Added 429 (Too Many Requests)
        allowed_methods=frozenset(['GET', 'HEAD']),
        respect_retry_after_header=True  # Honor server's retry-after header
    )
    
    # Use connection pooling with optimized settings
    adapter = HTTPAdapter(
        pool_connections=50,  # Increased for better connection reuse
        pool_maxsize=50,     # Increased pool size
        max_retries=retries,
        pool_block=False     # Non-blocking pool behavior
    )
    session.mount('http://', adapter)
    session.mount('https://', adapter)
    
    # Rotating User-Agents to prevent blocking
    user_agents = [
        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
        'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/15.0 Safari/605.1.15',
        'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:90.0) Gecko/20100101 Firefox/90.0',
        'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/92.0.4515.107 Safari/537.36'
    ]
    
    # Set optimized headers for performance
    session.headers.update({
        'User-Agent': random.choice(user_agents),
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.5',
        'Accept-Encoding': 'gzip, deflate',  # Enable compression
        'Connection': 'keep-alive',  # Enable connection reuse
        'Cache-Control': 'no-cache',
    })
    
    return session

def _extract_content_thread(task_id, url, output_format, include_text, include_headers, 
                          include_images, follow_links, clean_formatting, extract_metadata,
                          css_selector=None, xpath=None):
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
        
        # Create a shared session for all requests
        session = create_session()
        
        # Use ThreadPoolExecutor for concurrent requests
        max_workers = 25  # Increased for better performance - adjust based on server capacity
        
        # Update total pages if we're not following links
        if not follow_links:
            extraction_tasks[task_id]['total'] = 1
        
        # Smart adaptive rate limiting based on response times and errors
        def apply_rate_limiting(domain):
            current_time = time.time()
            
            # Check if this domain has a backoff period due to 429 errors
            if domain in domain_backoff_time:
                backoff_until = domain_backoff_time[domain]
                if current_time < backoff_until:
                    # Domain is in backoff period, sleep for shorter time
                    wait_time = backoff_until - current_time + random.uniform(0.5, 1.5)
                    logging.info(f"Domain {domain} in backoff period, sleeping {wait_time:.2f}s")
                    time.sleep(wait_time)
                    # After waiting, remove the backoff
                    del domain_backoff_time[domain]
            
            # Calculate average response time for adaptive limiting
            avg_response_time = 0
            if domain in domain_response_times and domain_response_times[domain]:
                recent_times = domain_response_times[domain][-10:]  # Last 10 requests
                avg_response_time = sum(recent_times) / len(recent_times)
            
            # Check error rate for this domain
            error_rate = domain_error_counts.get(domain, 0)
            
            # Adaptive minimum interval based on performance
            if error_rate > 3:  # High error rate
                adaptive_interval = MIN_REQUEST_INTERVAL * 2
            elif avg_response_time > 3.0:  # Slow responses
                adaptive_interval = MIN_REQUEST_INTERVAL * 1.5
            else:  # Good performance
                adaptive_interval = MIN_REQUEST_INTERVAL * 0.8
            
            # Ensure minimum delay between requests to same domain
            last_request_time = max(domain_request_times[domain]) if domain_request_times[domain] else 0
            time_since_last_request = current_time - last_request_time
            
            if time_since_last_request < adaptive_interval:
                # Ensure minimum delay between requests (no random component for speed)
                sleep_time = adaptive_interval - time_since_last_request
                time.sleep(sleep_time)
            
            # Clean up old request timestamps (older than 60 seconds)
            domain_request_times[domain] = [t for t in domain_request_times[domain] if current_time - t < 60]
            
            # Calculate current requests per minute
            requests_per_minute = len(domain_request_times[domain])
            
            # Determine rate limit for this domain - check for known restrictive domains first
            if domain in DOMAIN_SPECIFIC_RATE_LIMITS:
                rate_limit = DOMAIN_SPECIFIC_RATE_LIMITS[domain]
            else:
                # Use dynamic rate or default, adjusted based on performance
                base_rate = domain_request_rates.get(domain, MAX_DOMAIN_REQUESTS_PER_MINUTE)
                if error_rate > 3:
                    rate_limit = max(3, base_rate // 2)  # Reduce rate for error-prone domains
                elif avg_response_time < 1.0:  # Fast responses
                    rate_limit = min(60, base_rate * 1.5)  # Increase rate for fast domains
                else:
                    rate_limit = base_rate
            
            # Apply rate limiting if needed
            if requests_per_minute >= rate_limit:
                # Calculate delay - reduced for better performance
                delay = 60.0 / rate_limit  # More precise delay calculation
                time.sleep(delay)
                
                # Only reduce rate limit if we're seeing errors
                if error_rate > 2:
                    domain_request_rates[domain] = max(3, rate_limit - 1)
        
        # Process a single URL and return the results
        def process_url(current_url):
            try:
                # Handle special URL patterns before processing
                # Convert /blogs/ URLs to match the actual site structure for kindoasis.com
                if "kindoasis.com/blogs" in current_url:
                    # Fix for kindoasis.com which uses /blogs/news/ instead of /blogs/
                    if not "/blogs/news/" in current_url and not current_url.endswith("/news"):
                        if current_url.endswith("/blogs/"):
                            current_url = current_url.replace("/blogs/", "/blogs/news/")
                        elif current_url.endswith("/blogs"):
                            current_url = current_url + "/news"
                
                # Apply rate limiting by domain
                parsed_url = urllib.parse.urlparse(current_url)
                domain = parsed_url.netloc
                
                # Default to not using trafilatura (will use BS4)
                use_trafilatura = False
                
                # Track request start time for response time calculation
                request_start_time = time.time()
                
                # Only add minimal delay for known restrictive sites, not excessive
                if any(restrictive_domain in domain for restrictive_domain in ['kindoasis']):
                    # Reduced delay for better performance
                    time.sleep(random.uniform(1.0, 2.0))
                    use_trafilatura = True
                
                apply_rate_limiting(domain)
                
                # Record this request time
                domain_request_times[domain].append(time.time())
                
                # Use a more browser-like User-Agent to avoid being blocked
                headers = {
                    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
                    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
                    'Accept-Language': 'en-US,en;q=0.5',
                    'Connection': 'keep-alive',
                    'Upgrade-Insecure-Requests': '1',
                    'Cache-Control': 'max-age=0'
                }
                
                # Fetch the page content with optimized timeout
                try:
                    response = session.get(current_url, headers=headers, timeout=8)  # Reduced timeout
                    
                    # Track response time for adaptive rate limiting
                    response_time = time.time() - request_start_time
                    domain_response_times[domain].append(response_time)
                    # Keep only recent response times (last 20)
                    if len(domain_response_times[domain]) > 20:
                        domain_response_times[domain] = domain_response_times[domain][-20:]
                    
                    response.raise_for_status()
                    
                    # Check for 429 (Too Many Requests) status
                    if response.status_code == 429:
                        # Extract the Retry-After header if it exists
                        retry_after = response.headers.get('Retry-After')
                        
                        if retry_after and retry_after.isdigit():
                            # Explicit backoff time in seconds
                            backoff_time = int(retry_after)
                        else:
                            # Default exponential backoff: 30-60 seconds
                            backoff_time = random.uniform(30, 60)
                        
                        # Set a domain-wide backoff period (reduced)
                        domain_backoff_time[domain] = time.time() + min(30, backoff_time)  # Cap at 30 seconds
                        logging.warning(f"Rate limit (429) detected for {domain}, backing off for {min(30, backoff_time)}s")
                        
                        # Track error for adaptive rate limiting
                        domain_error_counts[domain] += 1
                        
                        # Reduce the rate limit for this domain
                        current_limit = domain_request_rates.get(domain, MAX_DOMAIN_REQUESTS_PER_MINUTE)
                        domain_request_rates[domain] = max(3, current_limit // 2)  # Cut in half but min 3 req/min
                        
                        # Sleep for reduced time
                        time.sleep(min(5, backoff_time/4))  # Reduced sleep time
                        raise Exception(f"Rate limited (429) by {domain}, backing off")
                    
                    html_content = response.content
                except requests.exceptions.RequestException as e:
                    # Track errors for adaptive rate limiting
                    domain_error_counts[domain] += 1
                    
                    # If we get connection errors, implement reduced backoff
                    if "429" in str(e) or "too many" in str(e).lower() or "rate limit" in str(e).lower():
                        # Reduced backoff times for better performance
                        if any(restrictive_domain in domain for restrictive_domain in ['kindoasis']):
                            backoff_time = random.uniform(20, 40)  # Reduced from 60-120 seconds
                            DOMAIN_SPECIFIC_RATE_LIMITS[domain] = 2  # Less conservative limit
                        else:
                            backoff_time = random.uniform(15, 30)  # Reduced from 45-90 seconds
                        
                        domain_backoff_time[domain] = time.time() + backoff_time
                        
                        # Less conservative rate limit
                        domain_request_rates[domain] = 3  # Increased from 1 request per minute
                        
                        logging.warning(f"Rate limit exceeded for {domain}, setting backoff of {backoff_time}s")
                        
                        # Try using trafilatura as a fallback with reduced timeout
                        try:
                            logging.info(f"Trying trafilatura as fallback for {domain}")
                            downloaded = trafilatura.fetch_url(current_url, timeout=15)  # Reduced timeout
                            if downloaded:
                                # Successfully retrieved with trafilatura
                                html_content = downloaded.encode('utf-8')
                                # Continue with normal processing instead of returning early
                            else:
                                raise Exception(f"Rate limited by {domain}, backing off for {backoff_time}s") from e
                        except Exception as trafilatura_e:
                            logging.error(f"Trafilatura fallback also failed for {domain}: {str(trafilatura_e)}")
                            raise Exception(f"Rate limited by {domain}, backing off for {backoff_time}s") from e
                    else:
                        # For other errors, just propagate
                        raise
                
                soup = None  # Initialize soup as None
                content = None
                
                # Use advanced selection if provided
                if css_selector or xpath:
                    # Parse the HTML
                    if css_selector:
                        # Use CSS selector with BeautifulSoup (use cached parser)
                        soup = BeautifulSoup(html_content, PARSER)
                        selected_elements = soup.select(css_selector)
                        
                        # Extract content from selected elements
                        content = []
                        for element in selected_elements:
                            content.append({
                                'type': 'custom',
                                'html': str(element),
                                'text': element.get_text(strip=True)
                            })
                    else:
                        # Use XPath with lxml (faster for xpath)
                        dom = lxml.html.fromstring(html_content)
                        selected_elements = dom.xpath(xpath)
                        
                        # Extract content from selected elements
                        content = []
                        for element in selected_elements:
                            # Convert element to string
                            element_html = etree.tostring(element, encoding='unicode')
                            element_text = element.text_content().strip() if hasattr(element, 'text_content') else str(element)
                            
                            content.append({
                                'type': 'custom',
                                'html': element_html,
                                'text': element_text
                            })
                    
                    # Create soup for metadata and links if needed
                    if (extract_metadata or follow_links) and not soup:
                        soup = BeautifulSoup(html_content, PARSER)
                        
                else:
                    # Optimized extraction - prefer BeautifulSoup for speed and consistency
                    if clean_formatting and not any(restrictive_domain in domain for restrictive_domain in ['kindoasis']):
                        # Only use trafilatura for non-restrictive sites when clean formatting is needed
                        try:
                            # Optimized trafilatura settings for speed
                            trafilatura_options = {
                                'include_links': False,  # Disabled for speed
                                'include_images': include_images,
                                'output_format': 'txt',
                                'favor_precision': False,  # Favor speed over precision
                                'include_comments': False,
                                'deduplicate': False,  # Skip deduplication for speed
                            }
                            
                            extracted_content = trafilatura.extract(html_content, **trafilatura_options)
                            
                            if extracted_content and len(extracted_content.strip()) > 100:
                                content = extracted_content
                                # Create soup only if needed for metadata/links
                                if extract_metadata or follow_links:
                                    soup = BeautifulSoup(html_content, PARSER)
                            else:
                                # Fallback to BeautifulSoup
                                soup = BeautifulSoup(html_content, PARSER)
                                content = extract_content_from_soup(soup, include_text, include_headers, include_images)
                        except Exception:
                            # Quick fallback to BeautifulSoup on any trafilatura error
                            soup = BeautifulSoup(html_content, PARSER)
                            content = extract_content_from_soup(soup, include_text, include_headers, include_images)
                    else:
                        # Use BeautifulSoup for structured extraction (faster path)
                        soup = BeautifulSoup(html_content, PARSER)
                        content = extract_content_from_soup(soup, include_text, include_headers, include_images)
                
                # Extract metadata if requested
                metadata = {}
                if extract_metadata and soup:
                    metadata = extract_metadata_from_soup(soup)
                
                # Create page data
                page_data = {
                    'url': current_url,
                    'content': content,
                    'metadata': metadata
                }
                
                # Find links if following links
                new_links = []
                if follow_links and soup:
                    new_links = find_links(soup, base_url, current_url)
                
                return {
                    'success': True,
                    'page_data': page_data,
                    'new_links': new_links
                }
                
            except Exception as e:
                logging.error(f"Error processing {current_url}: {str(e)}")
                return {
                    'success': False,
                    'error': str(e),
                    'url': current_url
                }
        
        # Start crawling with concurrent requests for better performance
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            while to_visit and len(visited_urls) < max_pages:
                # Get a batch of URLs to process
                batch_size = min(max_workers, len(to_visit))
                current_batch = []
                
                for _ in range(batch_size):
                    if not to_visit:
                        break
                    
                    current_url = to_visit.pop(0)
                    if current_url not in visited_urls:
                        current_batch.append(current_url)
                        visited_urls.add(current_url)
                
                if not current_batch:
                    continue
                
                # Update progress
                extraction_tasks[task_id]['current'] = len(visited_urls)
                
                # Process the batch concurrently
                future_to_url = {executor.submit(process_url, current_url): current_url for current_url in current_batch}
                
                # Collect results as they complete
                for future in future_to_url:
                    try:
                        result = future.result()
                        if result['success']:
                            page_contents.append(result['page_data'])
                            
                            # Add new links to visit
                            if follow_links:
                                for link in result['new_links']:
                                    if link not in visited_urls and link not in to_visit:
                                        to_visit.append(link)
                    except Exception as e:
                        logging.error(f"Future execution error: {str(e)}")
                
                # Update total pages if following links
                if follow_links:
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
    Extract content from a BeautifulSoup object with comprehensive extraction.
    Enhanced to match SimpleScraper's extraction quality.
    """
    content = []
    
    # Get page title
    title = soup.title.string if soup.title else ""
    if title:
        content.append({
            'type': 'header',
            'level': 1,
            'text': title.strip()
        })
    
    # Extract headers if requested
    if include_headers:
        for header_level in range(1, 7):
            headers = soup.find_all(f'h{header_level}')
            for header in headers:
                # Skip empty headers
                if not header.get_text().strip():
                    continue
                
                content.append({
                    'type': 'header',
                    'level': header_level,
                    'text': header.get_text().strip()
                })
    
    # Enhanced text extraction - get all text-containing elements
    if include_text:
        # Special handling for blog platforms
        # Check if this is a Shopify blog
        is_shopify_blog = bool(soup.find('meta', {'content': lambda x: x and 'shopify' in x.lower()})) or \
                           bool(soup.find('link', {'href': lambda x: x and 'shopify' in x.lower()}))
        
        # Look for blog article container
        article = soup.find('article') or soup.find('div', {'class': lambda x: x and ('article' in x.lower() or 'blog-post' in x.lower() or 'post-content' in x.lower())})
        
        # For specific blog platforms like Shopify, use their typical content structure
        if is_shopify_blog and article:
            # Extract article content using Shopify's typical structure
            article_content = article.find('div', {'class': ['rte', 'article__content', 'content']}) or article
            if article_content:
                extract_text_from_element(article_content, content, True)
        else:
            # Standard content extraction for non-specialized sites
            # Try to find the main content
            main_content = soup.find(['main', 'article']) or \
                          soup.find('div', {'id': lambda x: x and ('content' in x.lower() or 'main' in x.lower())}) or \
                          soup.find('div', {'class': lambda x: x and ('content' in x.lower() or 'main' in x.lower() or 'entry' in x.lower())})
            
            if main_content:
                # Extract from main content area
                extract_text_from_element(main_content, content, True)
            else:
                # Try to find blog-specific containers
                blog_content = soup.find('div', {'class': lambda x: x and ('blog' in x.lower() or 'post' in x.lower())})
                if blog_content:
                    extract_text_from_element(blog_content, content, True)
                else:
                    # Fallback to more aggressive extraction
                    body = soup.find('body')
                    if body:
                        # Try to identify key content containers - exclude obvious non-content
                        exclude_classes = ['header', 'footer', 'nav', 'menu', 'sidebar', 'comment', 'cookie', 'popup', 'banner']
                        
                        # Find large text blocks that likely represent content
                        potential_content = []
                        
                        # Look for content divs with substantial text (likely paragraphs)
                        for div in body.find_all(['div', 'section']):
                            # Skip obvious non-content areas
                            if any(cls in str(div.get('class', '')).lower() for cls in exclude_classes):
                                continue
                                
                            # Find paragraphs within the div
                            paragraphs = div.find_all('p')
                            if len(paragraphs) >= 2:  # Containers with multiple paragraphs are likely content
                                total_text_length = sum(len(p.get_text().strip()) for p in paragraphs)
                                if total_text_length > 200:  # Only consider substantial text
                                    potential_content.append((div, total_text_length))
                        
                        # Sort by text length (descending) and extract from the most content-rich containers
                        if potential_content:
                            sorted_content = sorted(potential_content, key=lambda x: x[1], reverse=True)
                            for container, _ in sorted_content[:3]:  # Take top 3 content-rich containers
                                extract_text_from_element(container, content, True)
                        else:
                            # Most aggressive fallback - extract all text from body
                            extract_text_from_element(body, content)
        
        # Always extract lists as they're important content
        lists = soup.find_all(['ul', 'ol'])
        for lst in lists:
            # Skip lists that are likely navigation or menus
            parent_classes = str(lst.parent.get('class', '')).lower()
            if any(nav_term in parent_classes for nav_term in ['nav', 'menu', 'footer', 'header']):
                continue
                
            items = lst.find_all('li')
            list_items = [item.get_text().strip() for item in items if item.get_text().strip()]
            if list_items:  # Only add non-empty lists
                content.append({
                    'type': 'list',
                    'items': list_items,
                    'ordered': lst.name == 'ol'
                })
                
        # Extract tables as they often contain structured data
        tables = soup.find_all('table')
        for table in tables:
            rows = table.find_all('tr')
            table_data = []
            for row in rows:
                cells = row.find_all(['td', 'th'])
                if cells:
                    table_data.append([cell.get_text().strip() for cell in cells])
            
            if table_data:
                content.append({
                    'type': 'table',
                    'data': table_data
                })
                
        # Extract important links - especially for blog index pages
        links = soup.find_all('a', href=True)
        for link in links:
            href = link.get('href', '')
            text = link.get_text().strip()
            
            # Focus on links that might be blog posts
            is_likely_post_link = False
            if text and len(text) > 20:  # Longer link text suggests article titles
                is_likely_post_link = True
            elif href and ('/blog/' in href or '/news/' in href or '/post/' in href or '/article/' in href):
                is_likely_post_link = True
                
            # Add important links but avoid duplicating content
            if is_likely_post_link and href and text and not any(item.get('text') == text for item in content if item.get('type') == 'text'):
                content.append({
                    'type': 'text',
                    'text': f"{text} ({href})"
                })
    
    # Extract images if requested
    if include_images:
        # First look for featured/hero images
        featured_img = soup.find('img', {'class': lambda x: x and any(cls in str(x).lower() for cls in ['featured', 'hero', 'main', 'primary'])})
        if featured_img:
            src = featured_img.get('src', '')
            alt = featured_img.get('alt', '')
            if src and not src.startswith('data:'):
                content.append({
                    'type': 'image',
                    'src': src,
                    'alt': alt
                })
        
        # Then get other content images
        for img in soup.find_all('img'):
            src = img.get('src', '')
            alt = img.get('alt', '')
            
            # Skip empty, very small, icons, or data URIs
            if not src or src.startswith('data:'):
                continue
            
            # Skip icons and tiny images by URL pattern
            if 'icon' in src.lower() or 'logo' in src.lower():
                continue
                
            # Skip already added featured image
            if featured_img and src == featured_img.get('src', ''):
                continue
                
            content.append({
                'type': 'image',
                'src': src,
                'alt': alt
            })
            
    return content

def extract_text_from_element(element, content, is_main_content=False):
    """
    Extract text from an element and its children,
    preserving important structure.
    Enhanced to capture more content similar to SimpleScraper.
    
    Args:
        element: The BeautifulSoup element to extract text from
        content: The list to append extracted content to
        is_main_content: Whether this is the main content area (more aggressive extraction)
    """
    # Process paragraphs (primary content elements)
    paragraphs = element.find_all('p')
    for p in paragraphs:
        p_text = p.get_text().strip()
        if p_text:  # Skip empty paragraphs
            content.append({
                'type': 'text',
                'text': p_text
            })
    
    # Process divs that likely function as paragraphs
    divs = element.find_all('div', recursive=False)
    for div in divs:
        # Skip divs that contain other structured elements unless this is main content
        if is_main_content or not div.find_all(['p', 'ul', 'ol', 'table', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6']):
            # For main content, we still want to process divs that might contain content
            # but don't have obvious paragraph elements
            div_text = div.get_text().strip()
            
            # Only include divs with substantial text, more aggressive for main content
            min_length = 10 if is_main_content else 20
            if div_text and len(div_text) > min_length:
                # Check if this text is not already included in content to avoid duplication
                if not any(item.get('text') == div_text for item in content if item.get('type') == 'text'):
                    content.append({
                        'type': 'text',
                        'text': div_text
                    })
    
    # Process sections and articles as they often contain important content
    if is_main_content:
        for section in element.find_all(['section', 'article'], recursive=False):
            section_text = section.get_text().strip()
            # Skip short or empty sections
            if section_text and len(section_text) > 50:
                # Check for contained paragraphs first
                section_paragraphs = section.find_all('p')
                if section_paragraphs:
                    # Extract text from each paragraph in the section
                    for p in section_paragraphs:
                        p_text = p.get_text().strip()
                        if p_text and not any(item.get('text') == p_text for item in content if item.get('type') == 'text'):
                            content.append({
                                'type': 'text',
                                'text': p_text
                            })
                else:
                    # No paragraphs, but still has substantial text
                    if not any(item.get('text') == section_text for item in content if item.get('type') == 'text'):
                        content.append({
                            'type': 'text',
                            'text': section_text
                        })
                
    # Process span elements that might contain standalone text
    spans = element.find_all('span', recursive=False)
    for span in spans:
        # Skip spans inside already processed elements
        if span.parent == element:  
            span_text = span.get_text().strip()
            # More aggressive length requirements for main content
            min_length = 10 if is_main_content else 20
            if span_text and len(span_text) > min_length:
                # Avoid duplication
                if not any(item.get('text') == span_text for item in content if item.get('type') == 'text'):
                    content.append({
                        'type': 'text',
                        'text': span_text
                    })
    
    # For blog platforms, look for common content elements
    if is_main_content:
        # Check for blockquotes, which often contain important content
        blockquotes = element.find_all('blockquote')
        for quote in blockquotes:
            quote_text = quote.get_text().strip()
            if quote_text and not any(item.get('text') == quote_text for item in content if item.get('type') == 'text'):
                content.append({
                    'type': 'text',
                    'text': quote_text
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
    Find links to other pages on the same domain.
    Enhanced to better handle blog content and pagination.
    """
    links = []
    
    # Find all <a> tags with prioritization for blog content
    for a_tag in soup.find_all('a', href=True):
        href = a_tag.get('href', '')
        
        # Skip empty links, anchors, javascript, mailto, etc.
        if not href or href.startswith('#') or href.startswith('javascript:') or href.startswith('mailto:'):
            continue
        
        # Resolve relative URLs
        if not href.startswith('http'):
            if href.startswith('/'):
                href = f"{base_url}{href}"
            else:
                # Handle relative paths properly
                base_path = '/'.join(current_url.split('/')[:-1]) if '/' in current_url.split('://')[-1] else current_url
                href = f"{base_path}/{href}"
        
        # Clean up the URL - remove trailing slashes for consistency
        if href.endswith('/'):
            href = href[:-1]
            
        # Remove fragments and query parameters for comparison
        clean_href = href.split('#')[0].split('?')[0]
        
        # Check if the link is on the same domain
        parsed_href = urllib.parse.urlparse(clean_href)
        parsed_base = urllib.parse.urlparse(base_url)
        
        if parsed_href.netloc == parsed_base.netloc:
            # Special handling for blog content - prioritize articles
            # For kindoasis.com and similar sites with blog content
            if "blogs/news" in clean_href or "blog/" in clean_href or "/post/" in clean_href or "/article/" in clean_href:
                # This is likely a blog article - add with high priority
                if clean_href not in links:
                    links.append(clean_href)
            # Handle pagination links with special priority for blogs
            elif "page=" in href or "pagination" in href.lower() or any(x in href.lower() for x in ["/page/", "/p/"]):
                # This is likely a pagination link
                if clean_href not in links:
                    links.append(clean_href)
            # Add other domain links
            elif clean_href not in links:
                links.append(clean_href)
    
    return links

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
                
                elif item_type == 'custom':
                    text = item.get('text', '')
                    markdown.append(f"{text}\n\n")
        
        markdown.append("\n---\n\n")
    
    return "".join(markdown)

def format_as_json(page_contents):
    """
    Format page contents as JSON.
    """
    return json.dumps(page_contents, indent=2)

def format_as_csv(page_contents):
    """
    Format page contents as CSV, matching SimpleScraper's output format exactly.
    Enhanced to provide comprehensive content extraction for blog content.
    """
    output = StringIO()
    csv_writer = csv.writer(output)
    
    # Write header row - use SimpleScraper format (matching their exact order)
    csv_writer.writerow(['date_scraped_timestamp', 'text', 'url', 'page_title', 'host'])
    
    # Write data rows
    for page in page_contents:
        url = page['url']
        
        # Current timestamp in milliseconds (like SimpleScraper)
        timestamp = int(time.time() * 1000)
        
        # Extract hostname from URL
        parsed_url = urllib.parse.urlparse(url)
        hostname = parsed_url.netloc
        
        # Get title from metadata or from the first header if available
        title = page['metadata'].get('title', '') if page['metadata'] else ''
        if not title and page['content'] and not isinstance(page['content'], str):
            # Try to find a title from content headers
            for item in page['content']:
                if item.get('type') == 'header' and item.get('level') == 1:
                    title = item.get('text', '')
                    if title:
                        break
        
        # Combine all content into a single comprehensive text
        if isinstance(page['content'], str):
            content = page['content']
        else:
            # Process all content types and extract text
            content_parts = []
            
            # Special formatting for blog content - preserve line spacing like SimpleScraper
            # First add headers with spacing
            for item in page['content']:
                if item.get('type') == 'header':
                    header_text = item.get('text', '').strip()
                    if header_text:
                        # Add blank line before headers
                        if content_parts:
                            content_parts.append('')  # Add blank line
                        content_parts.append(header_text)
                        content_parts.append('')  # Add blank line after header
            
            # Then add all text content with proper spacing
            for item in page['content']:
                if item.get('type') == 'text' or item.get('type') == 'custom':
                    text = item.get('text', '').strip()
                    if text:
                        content_parts.append(text)
                        
                        # For larger paragraphs, add spacing after
                        if len(text) > 100:
                            content_parts.append('')  # Add blank line after long paragraphs
            
            # Add list items with proper formatting
            for item in page['content']:
                if item.get('type') == 'list':
                    items = item.get('items', [])
                    if items:
                        content_parts.append('')  # Add blank line before list
                        for i, list_item in enumerate(items):
                            if list_item.strip():
                                prefix = f"{i+1}. " if item.get('ordered', False) else "* "
                                content_parts.append(f"{prefix}{list_item.strip()}")
                        content_parts.append('')  # Add blank line after list
            
            # Add table content if any
            for item in page['content']:
                if item.get('type') == 'table':
                    table_data = item.get('data', [])
                    if table_data:
                        content_parts.append('')  # Add blank line before table
                        for row in table_data:
                            row_text = ' | '.join([cell for cell in row if cell.strip()])
                            if row_text.strip():
                                content_parts.append(row_text.strip())
                        content_parts.append('')  # Add blank line after table
            
            # Join with newlines to preserve formatting like SimpleScraper
            content = '\n'.join(content_parts)
        
        # Clean up any excessive whitespace (similar to SimpleScraper's output)
        content = re.sub(r'\n{3,}', '\n\n', content)  # Replace 3+ newlines with 2
        
        # Strip leading/trailing whitespace
        content = content.strip()
        
        # Write the row in SimpleScraper format (matching their exact column order)
        csv_writer.writerow([timestamp, content, url, title, hostname])
    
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