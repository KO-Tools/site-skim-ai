/**
 * SiteSkimAI - Main JavaScript
 * Handles UI interaction and coordinates with the crawler
 */

// DOM Elements
const urlForm = document.getElementById('urlForm');
const urlInput = document.getElementById('urlInput');
const urlValidation = document.getElementById('urlValidation');
const extractButton = document.getElementById('extractButton');
const optionsToggle = document.getElementById('optionsToggle');
const optionsContent = document.getElementById('optionsContent');
const formatOptions = document.querySelectorAll('input[name="format"]');
const elementOptions = document.querySelectorAll('input[name="elements"]');
const advancedOptions = document.querySelectorAll('input[name="advanced"]');
const progressTracker = document.getElementById('progressTracker');
const progressBar = document.getElementById('progressBar');
const pagesCounter = document.getElementById('pagesCounter');
const progressStatus = document.getElementById('progressStatus');
const resultsCard = document.getElementById('resultsCard');
const resultsContent = document.getElementById('resultsContent');
const copyButton = document.getElementById('copyButton');
const downloadButton = document.getElementById('downloadButton');
const sendToAIButton = document.getElementById('sendToAIButton');
const errorMessage = document.getElementById('errorMessage');
const exampleButtons = document.querySelectorAll('.try-example-button');

// API base config
const API_BASE = window.API_BASE || '/api';

// Globals
let taskId = null;
let progressInterval = null;
let outputFormat = 'markdown';
let extractionCompleted = false;

// Initialize
document.addEventListener('DOMContentLoaded', () => {
  // Set up event listeners
  urlForm.addEventListener('submit', handleFormSubmit);
  optionsToggle.addEventListener('click', toggleOptions);
  copyButton.addEventListener('click', copyResults);
  downloadButton.addEventListener('click', downloadResults);
  sendToAIButton.addEventListener('click', sendToAI);
  
  // URL validation as user types
  urlInput.addEventListener('input', checkUrlValidity);
  
  // Example buttons
  exampleButtons.forEach(button => {
    button.addEventListener('click', () => {
      const url = button.getAttribute('data-url');
      if (url) {
        urlInput.value = url;
        urlInput.scrollIntoView({ behavior: 'smooth' });
        urlInput.focus();
      }
    });
  });
  
  // Format selection
  formatOptions.forEach(option => {
    option.addEventListener('change', () => {
      if (option.checked) {
        outputFormat = option.value;
      }
    });
  });
});

/**
 * Handle form submission
 * @param {Event} e - Form submit event
 */
async function handleFormSubmit(e) {
  e.preventDefault();
  
  // Validate URL
  const url = urlInput.value.trim();
  if (!url) {
    showError('Please enter a URL');
    return;
  }
  
  // Basic URL validation
  if (!isValidUrl(url)) {
    showError('Please enter a valid URL (e.g. https://example.com)');
    return;
  }
  
  // Hide any previous error
  hideError();
  
  // Get options
  const options = getExtractionOptions();
  
  // Update UI for extraction process
  setExtractionInProgress(true);
  
  try {
    // Start extraction
    const response = await fetch(`${API_BASE}/scrape`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json'
      },
      body: JSON.stringify({
        url: url,
        format: options.format,
        includeText: options.includeText,
        includeHeaders: options.includeHeaders,
        includeImages: options.includeImages,
        followLinks: options.followLinks,
        cleanFormatting: options.cleanFormatting,
        extractMetadata: options.extractMetadata
      })
    });
    
    const data = await response.json();
    
    if (!response.ok || !data.success) {
      throw new Error(data.error || 'Failed to start extraction');
    }
    
    // Save task ID and start polling for progress
    taskId = data.taskId;
    startProgressPolling();
    
  } catch (error) {
    console.error('Extraction error:', error);
    showError(error.message || 'An error occurred while extracting content');
    setExtractionInProgress(false);
  }
}

/**
 * Collect extraction options from UI
 * @returns {Object} Extraction options
 */
function getExtractionOptions() {
  // Get selected format
  const format = document.querySelector('input[name="format"]:checked')?.value || 'markdown';
  
  // Get element options
  const includeText = document.getElementById('includeText')?.checked || false;
  const includeHeaders = document.getElementById('includeHeaders')?.checked || false;
  const includeImages = document.getElementById('includeImages')?.checked || false;
  
  // Get advanced options
  const followLinks = document.getElementById('followLinks')?.checked || false;
  const cleanFormatting = document.getElementById('cleanFormatting')?.checked || false;
  const extractMetadata = document.getElementById('extractMetadata')?.checked || false;
  
  return {
    format,
    includeText,
    includeHeaders,
    includeImages,
    followLinks,
    cleanFormatting,
    extractMetadata
  };
}

/**
 * Start polling for extraction progress
 */
function startProgressPolling() {
  // Clear any existing interval
  if (progressInterval) {
    clearInterval(progressInterval);
  }
  
  // Show progress tracker
  progressTracker.style.display = 'block';
  
  // Initial progress update
  updateProgress();
  
  // Set up polling interval (every 1 second)
  progressInterval = setInterval(() => {
    updateProgress();
  }, 1000);
}

/**
 * Update progress information
 */
async function updateProgress() {
  if (!taskId) return;
  
  try {
    // Add cache-busting parameter to prevent browser caching
    const timestamp = new Date().getTime();
    const response = await fetch(`${API_BASE}/progress?taskId=${taskId}&_=${timestamp}`, {
      method: 'GET',
      headers: {
        'Cache-Control': 'no-cache',
        'Pragma': 'no-cache'
      }
    });
    
    // Handle response errors
    if (!response.ok) {
      const errorText = await response.text();
      throw new Error(`Server error: ${response.status} - ${errorText}`);
    }
    
    // Parse JSON
    const data = await response.json();
    
    if (!data.success) {
      // If the server reported an error but the request was successful
      throw new Error(data.error || 'Server reported failure');
    }
    
    // Update progress UI
    const current = parseInt(data.current) || 0;
    const total = parseInt(data.total) || 1;
    const status = data.status || 'unknown';
    
    // Calculate progress percentage (ensure it's between 0-100)
    const percentage = Math.min(Math.max(Math.round((current / Math.max(total, 1)) * 100), 0), 100);
    
    // Update progress bar
    progressBar.style.width = `${percentage}%`;
    
    // Update pages counter
    pagesCounter.textContent = `${current} / ${total} pages`;
    
    // Update status text
    progressStatus.textContent = getStatusText(status);
    
    // Check if extraction is completed
    if (status === 'completed' && data.result) {
      // Stop polling
      clearInterval(progressInterval);
      progressInterval = null;
      
      // Show results
      showResults(data.result);
      
      // Update UI
      setExtractionInProgress(false);
      extractionCompleted = true;
    } else if (status === 'error') {
      // Stop polling
      clearInterval(progressInterval);
      progressInterval = null;
      
      // Show error
      showError(data.error || 'An error occurred during extraction');
      
      // Update UI
      setExtractionInProgress(false);
    }
    
  } catch (error) {
    console.error('Progress update error:', error);
    
    // Log the details to help debug
    try {
      console.log("TaskID:", taskId);
    } catch (e) {}
    
    // We don't want to stop polling immediately on errors
    // Only show the error message, but keep polling
    progressStatus.textContent = 'Updating progress...';
    
    // After multiple consecutive errors we might want to stop
    // But we'll let it keep trying for now
  }
}

/**
 * Get human-readable status text
 * @param {string} status - Status code
 * @returns {string} Human-readable status
 */
function getStatusText(status) {
  switch (status) {
    case 'starting':
      return 'Preparing extraction...';
    case 'crawling':
      return 'Crawling pages...';
    case 'processing':
      return 'Processing content...';
    case 'completed':
      return 'Extraction completed';
    case 'error':
      return 'Error during extraction';
    default:
      return 'Working...';
  }
}

/**
 * Show extraction results
 * @param {string} result - Extraction result
 */
function showResults(result) {
  // Display results card
  resultsCard.style.display = 'block';
  
  // Set content based on format
  if (outputFormat === 'json') {
    try {
      // Try to pretty-print JSON
      const jsonObj = JSON.parse(result);
      result = JSON.stringify(jsonObj, null, 2);
    } catch (e) {
      // If parsing fails, use the original string
      console.warn('Failed to parse JSON for pretty-printing', e);
    }
  }
  
  // Set results content
  resultsContent.innerHTML = `<pre>${escapeHtml(result)}</pre>`;
  
  // Scroll to results
  resultsCard.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

/**
 * Copy results to clipboard
 */
async function copyResults() {
  if (!resultsContent.textContent) return;
  
  try {
    await navigator.clipboard.writeText(resultsContent.textContent);
    
    // Show success feedback
    const originalText = copyButton.innerHTML;
    copyButton.innerHTML = '<i class="fas fa-check"></i> Copied!';
    
    // Reset button after 2 seconds
    setTimeout(() => {
      copyButton.innerHTML = originalText;
    }, 2000);
    
  } catch (error) {
    console.error('Copy to clipboard error:', error);
    showError('Failed to copy to clipboard');
  }
}

/**
 * Download results as a file
 */
function downloadResults() {
  if (!resultsContent.textContent) return;
  
  // Create a blob with the content
  const content = resultsContent.textContent;
  const blob = new Blob([content], { type: getContentType() });
  
  // Create a download link
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = getFileName();
  
  // Trigger download
  document.body.appendChild(a);
  a.click();
  
  // Clean up
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

/**
 * Get content type based on output format
 * @returns {string} MIME type
 */
function getContentType() {
  switch (outputFormat) {
    case 'json':
      return 'application/json';
    case 'csv':
      return 'text/csv';
    default:
      return 'text/markdown';
  }
}

/**
 * Get file name based on URL and format
 * @returns {string} File name
 */
function getFileName() {
  const url = urlInput.value.trim();
  let domain = '';
  
  try {
    domain = new URL(url).hostname.replace(/^www\./, '');
  } catch (e) {
    domain = 'extracted';
  }
  
  const date = new Date().toISOString().split('T')[0];
  
  switch (outputFormat) {
    case 'json':
      return `${domain}-${date}.json`;
    case 'csv':
      return `${domain}-${date}.csv`;
    default:
      return `${domain}-${date}.md`;
  }
}

/**
 * Send results to AI tools
 */
function sendToAI() {
  if (!resultsContent.textContent) return;
  
  // Get content
  const content = resultsContent.textContent;
  
  // List of AI tools and their URLs
  const aiTools = [
    { name: 'ChatGPT', url: 'https://chat.openai.com/' },
    { name: 'Claude', url: 'https://claude.ai/' }
  ];
  
  // Create a modal dialog for AI tool selection
  const modal = document.createElement('div');
  modal.className = 'modal fade';
  modal.id = 'aiToolModal';
  modal.tabIndex = '-1';
  modal.setAttribute('aria-labelledby', 'aiToolModalLabel');
  modal.setAttribute('aria-hidden', 'true');
  
  modal.innerHTML = `
    <div class="modal-dialog">
      <div class="modal-content">
        <div class="modal-header">
          <h5 class="modal-title" id="aiToolModalLabel">Send to AI</h5>
          <button type="button" class="btn-close" data-bs-dismiss="modal" aria-label="Close"></button>
        </div>
        <div class="modal-body">
          <p>Select an AI tool to send the extracted content to:</p>
          <div class="list-group">
            ${aiTools.map(tool => `
              <a href="${tool.url}" class="list-group-item list-group-item-action" target="_blank" rel="noopener noreferrer">
                ${tool.name}
              </a>
            `).join('')}
          </div>
          <div class="mt-3">
            <p class="small text-muted">
              Note: You'll need to manually paste the content into the AI tool after opening it.
              The content has been copied to your clipboard.
            </p>
          </div>
        </div>
        <div class="modal-footer">
          <button type="button" class="btn btn-secondary" data-bs-dismiss="modal">Close</button>
        </div>
      </div>
    </div>
  `;
  
  // Add modal to body
  document.body.appendChild(modal);
  
  // Copy content to clipboard
  navigator.clipboard.writeText(content)
    .then(() => {
      // Show success message
      const successAlert = document.createElement('div');
      successAlert.className = 'alert alert-success mt-3';
      successAlert.textContent = 'Content copied to clipboard!';
      modal.querySelector('.modal-body').appendChild(successAlert);
    })
    .catch(err => {
      console.error('Failed to copy content:', err);
      // Show error message
      const errorAlert = document.createElement('div');
      errorAlert.className = 'alert alert-danger mt-3';
      errorAlert.textContent = 'Failed to copy content to clipboard.';
      modal.querySelector('.modal-body').appendChild(errorAlert);
    });
  
  // Create and initialize the modal
  const bsModal = new bootstrap.Modal(modal);
  bsModal.show();
  
  // Clean up when the modal is hidden
  modal.addEventListener('hidden.bs.modal', () => {
    document.body.removeChild(modal);
  });
}

/**
 * Toggle options panel visibility
 */
function toggleOptions() {
  const isVisible = optionsContent.style.display !== 'none';
  
  if (isVisible) {
    optionsContent.style.display = 'none';
    optionsToggle.innerHTML = 'Show Options <i class="fas fa-chevron-down"></i>';
  } else {
    optionsContent.style.display = 'block';
    optionsToggle.innerHTML = 'Hide Options <i class="fas fa-chevron-up"></i>';
  }
}

/**
 * Set UI state for extraction in progress
 * @param {boolean} inProgress - Whether extraction is in progress
 */
function setExtractionInProgress(inProgress) {
  if (inProgress) {
    // Disable form elements
    extractButton.disabled = true;
    extractButton.innerHTML = '<span class="spinner"></span> Extracting...';
    urlInput.disabled = true;
    
    // Hide results if showing
    if (!extractionCompleted) {
      resultsCard.style.display = 'none';
    }
    
  } else {
    // Enable form elements
    extractButton.disabled = false;
    extractButton.innerHTML = 'Extract Your Data';
    urlInput.disabled = false;
  }
}

/**
 * Show error message
 * @param {string} message - Error message
 */
function showError(message) {
  errorMessage.textContent = message;
  errorMessage.style.display = 'block';
}

/**
 * Hide error message
 */
function hideError() {
  errorMessage.style.display = 'none';
}

/**
 * Validate URL format
 * @param {string} url - URL to validate
 * @returns {boolean} Whether URL is valid
 */
function isValidUrl(url) {
  try {
    new URL(url);
    return true;
  } catch (e) {
    return false;
  }
}

/**
 * Escape HTML to prevent XSS
 * @param {string} html - String to escape
 * @returns {string} Escaped string
 */
function escapeHtml(html) {
  const div = document.createElement('div');
  div.textContent = html;
  return div.innerHTML;
}

/**
 * Check URL validity and show indicator
 */
function checkUrlValidity() {
  const url = urlInput.value.trim();
  
  // Hide validation message by default
  urlValidation.style.display = 'none';
  
  // Check if URL is valid
  if (url && isValidUrl(url)) {
    // Show the validation message
    urlValidation.style.display = 'flex';
  }
}
