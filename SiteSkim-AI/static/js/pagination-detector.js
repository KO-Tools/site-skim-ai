/**
 * SiteSkimAI - Pagination Detector
 * Provides pagination detection and handling
 */

/**
 * Detect pagination elements on a page
 * @param {Document} dom - DOM document
 * @param {string} url - Current page URL
 * @returns {Object} Pagination information
 */
function detectPagination(dom, url) {
  const paginationInfo = {
    detected: false,
    type: null,
    pages: [],
    currentPage: null,
    nextPage: null,
    previousPage: null,
    totalPages: null
  };
  
  try {
    // Parse current URL
    const currentUrl = new URL(url);
    const urlParams = new URLSearchParams(currentUrl.search);
    const urlPath = currentUrl.pathname;
    
    // Check for common pagination elements
    const paginationElements = [
      dom.querySelector('.pagination'),
      dom.querySelector('.pager'),
      dom.querySelector('ul.pages'),
      dom.querySelector('nav[role="pagination"]'),
      dom.querySelector('nav[aria-label="pagination"]'),
      dom.querySelector('[data-testid="pagination"]'),
      dom.querySelector('.nav-links'), // WordPress common class
      dom.querySelector('.wp-pagenavi') // WordPress plugin
    ].filter(el => el !== null);
    
    if (paginationElements.length > 0) {
      paginationInfo.detected = true;
      paginationInfo.type = 'element';
      
      const paginationElement = paginationElements[0];
      const links = paginationElement.querySelectorAll('a');
      
      // Extract page links
      for (const link of links) {
        const href = link.getAttribute('href');
        if (!href) continue;
        
        const linkUrl = resolveUrl(href, url);
        const pageNum = extractPageNumber(linkUrl, url);
        
        // Only add if we could extract a page number
        if (pageNum !== null) {
          paginationInfo.pages.push({
            url: linkUrl,
            pageNumber: pageNum,
            text: link.textContent.trim()
          });
        }
        
        // Check for next/previous links
        const linkText = link.textContent.trim().toLowerCase();
        const ariaLabel = (link.getAttribute('aria-label') || '').toLowerCase();
        const rel = (link.getAttribute('rel') || '').toLowerCase();
        
        // Detect next link
        if (rel === 'next' || 
            linkText === 'next' || 
            linkText === '>' || 
            linkText === '›' || 
            linkText === '»' || 
            ariaLabel.includes('next')) {
          paginationInfo.nextPage = linkUrl;
        }
        
        // Detect previous link
        if (rel === 'prev' || 
            linkText === 'previous' || 
            linkText === 'prev' || 
            linkText === '<' || 
            linkText === '‹' || 
            linkText === '«' || 
            ariaLabel.includes('previous') || 
            ariaLabel.includes('prev')) {
          paginationInfo.previousPage = linkUrl;
        }
      }
      
      // Extract current page
      const currentPageElement = paginationElement.querySelector('.current, .active, [aria-current="page"]');
      if (currentPageElement) {
        paginationInfo.currentPage = parseInt(currentPageElement.textContent.trim(), 10) || 1;
      } else {
        // Try to extract from URL
        paginationInfo.currentPage = getCurrentPageFromUrl(url);
      }
      
      // Find total pages
      paginationInfo.totalPages = calculateTotalPages(paginationInfo.pages);
      
    } else {
      // Check for URL-based pagination if no pagination element found
      paginationInfo.detected = detectUrlPagination(url);
      
      if (paginationInfo.detected) {
        paginationInfo.type = 'url';
        paginationInfo.currentPage = getCurrentPageFromUrl(url);
        
        // For URL-based pagination, generate potential next/prev URLs
        const urlPattern = detectUrlPaginationPattern(url);
        
        if (urlPattern.type) {
          paginationInfo.pages = generatePaginationLinks(url, urlPattern, paginationInfo.currentPage);
          
          if (paginationInfo.currentPage > 1) {
            paginationInfo.previousPage = generatePageUrl(url, urlPattern, paginationInfo.currentPage - 1);
          }
          
          paginationInfo.nextPage = generatePageUrl(url, urlPattern, paginationInfo.currentPage + 1);
          
          // For URL pagination, we can't reliably determine total pages
          paginationInfo.totalPages = null;
        }
      }
    }
    
  } catch (e) {
    console.warn('Error detecting pagination:', e);
  }
  
  return paginationInfo;
}

/**
 * Extract page number from a URL
 * @param {string} url - URL to analyze
 * @param {string} baseUrl - Base URL for comparison
 * @returns {number|null} Page number or null if not found
 */
function extractPageNumber(url, baseUrl) {
  try {
    const parsedUrl = new URL(url);
    const queryParams = new URLSearchParams(parsedUrl.search);
    const path = parsedUrl.pathname;
    
    // Check common query parameters
    for (const param of ['page', 'p', 'pg', 'paged', 'pagina', 'pagenumber']) {
      if (queryParams.has(param)) {
        const value = queryParams.get(param);
        const pageNum = parseInt(value, 10);
        if (!isNaN(pageNum)) {
          return pageNum;
        }
      }
    }
    
    // Check for pages in URL segments: /page/2/, /p/2/
    const pageSegmentPatterns = [
      /\/page\/(\d+)(?:\/|$)/i,
      /\/p\/(\d+)(?:\/|$)/i,
      /\/pages\/(\d+)(?:\/|$)/i
    ];
    
    for (const pattern of pageSegmentPatterns) {
      const match = path.match(pattern);
      if (match) {
        return parseInt(match[1], 10);
      }
    }
    
    // Check for numerical segments that differ from base URL
    if (baseUrl) {
      const basePath = new URL(baseUrl).pathname;
      const baseParts = basePath.split('/').filter(Boolean);
      const urlParts = path.split('/').filter(Boolean);
      
      // If paths have same length but one segment differs and is numeric
      if (baseParts.length === urlParts.length) {
        for (let i = 0; i < baseParts.length; i++) {
          if (baseParts[i] !== urlParts[i] && /^\d+$/.test(urlParts[i])) {
            return parseInt(urlParts[i], 10);
          }
        }
      }
    }
    
    // Check for pages in URL fragment: #page-2
    const hash = parsedUrl.hash;
    const fragmentMatch = hash.match(/#(?:page|p)-(\d+)$/i);
    if (fragmentMatch) {
      return parseInt(fragmentMatch[1], 10);
    }
    
    return null;
  } catch (e) {
    console.warn('Error extracting page number:', e);
    return null;
  }
}

/**
 * Get current page number from URL
 * @param {string} url - URL to analyze
 * @returns {number} Current page number (defaults to 1)
 */
function getCurrentPageFromUrl(url) {
  const pageNum = extractPageNumber(url, null);
  return pageNum !== null ? pageNum : 1;
}

/**
 * Calculate total pages from pagination links
 * @param {Array} pages - Array of pagination links
 * @returns {number|null} Total pages or null if can't determine
 */
function calculateTotalPages(pages) {
  if (!pages || pages.length === 0) {
    return null;
  }
  
  // Extract page numbers
  const pageNumbers = pages
    .map(page => page.pageNumber)
    .filter(num => num !== null && !isNaN(num));
  
  if (pageNumbers.length === 0) {
    return null;
  }
  
  // Return highest page number
  return Math.max(...pageNumbers);
}

/**
 * Detect if URL uses pagination
 * @param {string} url - URL to analyze
 * @returns {boolean} Whether URL uses pagination
 */
function detectUrlPagination(url) {
  try {
    const parsedUrl = new URL(url);
    const queryParams = new URLSearchParams(parsedUrl.search);
    const path = parsedUrl.pathname;
    
    // Check common query parameters
    for (const param of ['page', 'p', 'pg', 'paged', 'pagina', 'pagenumber']) {
      if (queryParams.has(param)) {
        return true;
      }
    }
    
    // Check for pages in URL segments
    const pageSegmentPatterns = [
      /\/page\/\d+(?:\/|$)/i,
      /\/p\/\d+(?:\/|$)/i,
      /\/pages\/\d+(?:\/|$)/i
    ];
    
    for (const pattern of pageSegmentPatterns) {
      if (pattern.test(path)) {
        return true;
      }
    }
    
    // Check for pages in URL fragment
    const hash = parsedUrl.hash;
    if (/#(?:page|p)-\d+$/i.test(hash)) {
      return true;
    }
    
    return false;
  } catch (e) {
    console.warn('Error detecting URL pagination:', e);
    return false;
  }
}

/**
 * Detect URL pagination pattern
 * @param {string} url - URL to analyze
 * @returns {Object} Pagination pattern info
 */
function detectUrlPaginationPattern(url) {
  try {
    const parsedUrl = new URL(url);
    const queryParams = new URLSearchParams(parsedUrl.search);
    const path = parsedUrl.pathname;
    
    // Check query parameters
    for (const param of ['page', 'p', 'pg', 'paged', 'pagina', 'pagenumber']) {
      if (queryParams.has(param)) {
        return {
          type: 'query',
          param: param
        };
      }
    }
    
    // Check path segments
    const pathPatterns = [
      { regex: /\/page\/(\d+)(?:\/|$)/i, prefix: '/page/' },
      { regex: /\/p\/(\d+)(?:\/|$)/i, prefix: '/p/' },
      { regex: /\/pages\/(\d+)(?:\/|$)/i, prefix: '/pages/' }
    ];
    
    for (const pattern of pathPatterns) {
      const match = path.match(pattern.regex);
      if (match) {
        return {
          type: 'path',
          prefix: pattern.prefix
        };
      }
    }
    
    // Check fragments
    const hash = parsedUrl.hash;
    const fragmentMatch = hash.match(/#(page|p)-(\d+)$/i);
    if (fragmentMatch) {
      return {
        type: 'fragment',
        prefix: `#${fragmentMatch[1]}-`
      };
    }
    
    return { type: null };
  } catch (e) {
    console.warn('Error detecting pagination pattern:', e);
    return { type: null };
  }
}

/**
 * Generate pagination links based on detected pattern
 * @param {string} url - Base URL
 * @param {Object} pattern - Pagination pattern
 * @param {number} currentPage - Current page number
 * @returns {Array} Array of pagination links
 */
function generatePaginationLinks(url, pattern, currentPage) {
  const links = [];
  
  // Generate links for a reasonable range (e.g., current page ±5)
  const start = Math.max(1, currentPage - 5);
  const end = currentPage + 5;
  
  for (let i = start; i <= end; i++) {
    if (i === 0) continue; // Skip page 0
    
    const pageUrl = generatePageUrl(url, pattern, i);
    links.push({
      url: pageUrl,
      pageNumber: i,
      text: i.toString()
    });
  }
  
  return links;
}

/**
 * Generate a URL for a specific page
 * @param {string} url - Base URL
 * @param {Object} pattern - Pagination pattern
 * @param {number} pageNumber - Target page number
 * @returns {string} Generated URL
 */
function generatePageUrl(url, pattern, pageNumber) {
  try {
    const parsedUrl = new URL(url);
    
    if (pattern.type === 'query') {
      const queryParams = new URLSearchParams(parsedUrl.search);
      queryParams.set(pattern.param, pageNumber.toString());
      parsedUrl.search = queryParams.toString();
      return parsedUrl.toString();
    }
    
    if (pattern.type === 'path') {
      const pathSegments = parsedUrl.pathname.split('/').filter(Boolean);
      
      // Check if the pattern is already in the path
      const patternPrefix = pattern.prefix.replace(/\//g, '');
      const prefixIndex = pathSegments.findIndex(segment => segment === patternPrefix);
      
      if (prefixIndex !== -1 && prefixIndex < pathSegments.length - 1) {
        // Replace the existing page number
        pathSegments[prefixIndex + 1] = pageNumber.toString();
      } else {
        // Add the pattern to the end of the path
        pathSegments.push(patternPrefix, pageNumber.toString());
      }
      
      parsedUrl.pathname = `/${pathSegments.join('/')}/`;
      return parsedUrl.toString();
    }
    
    if (pattern.type === 'fragment') {
      parsedUrl.hash = `${pattern.prefix}${pageNumber}`;
      return parsedUrl.toString();
    }
    
    return url;
  } catch (e) {
    console.warn('Error generating page URL:', e);
    return url;
  }
}

/**
 * Resolve a relative URL against a base URL
 * @param {string} relativeUrl - Relative URL to resolve
 * @param {string} baseUrl - Base URL to resolve against
 * @returns {string} Resolved URL
 */
function resolveUrl(relativeUrl, baseUrl) {
  try {
    // If relativeUrl is already absolute, return it
    if (relativeUrl.match(/^https?:\/\//i)) {
      return relativeUrl;
    }
    
    // Resolve against base URL
    return new URL(relativeUrl, baseUrl).toString();
  } catch (e) {
    console.warn('Error resolving URL:', e);
    return relativeUrl;
  }
}

// Export functions for use in main crawler
if (typeof module !== 'undefined' && module.exports) {
  module.exports = {
    detectPagination,
    extractPageNumber,
    getCurrentPageFromUrl
  };
}
