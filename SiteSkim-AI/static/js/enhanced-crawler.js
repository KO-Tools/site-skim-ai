/**
 * SiteSkimAI - Enhanced Crawler
 * Provides advanced crawling capabilities
 */

// Configuration
const CRAWL_CONFIG = {
  MAX_DEPTH: 10,            // Maximum depth for recursive crawling
  MAX_PAGES: 1000,          // Maximum number of pages to crawl
  CONCURRENT_REQUESTS: 5,   // Number of concurrent requests
  REQUEST_DELAY: 500,       // Delay between requests in milliseconds
  TIMEOUT: 30000,           // Request timeout in milliseconds
  RESPECT_ROBOTS_TXT: true, // Whether to respect robots.txt
  USER_AGENT: 'SiteSkimAI/1.0' // User agent string
};

/**
 * Detect dynamic content loading on a page
 * @param {Object} pageInfo - Page information
 * @returns {boolean} Whether page uses dynamic content loading
 */
function detectDynamicContent(pageInfo) {
  // Check for common JavaScript frameworks
  const jsFrameworks = [
    'react', 'vue', 'angular', 'jquery', 'ember', 'backbone',
    'next', 'nuxt', 'gatsby', 'svelte'
  ];
  
  // Check for common indicators in HTML
  const dynamicIndicators = [
    'data-react-', 'ng-', 'v-', 'x-data', '[x-', '@vue'
  ];
  
  // Check scripts for frameworks
  const hasFrameworkScript = jsFrameworks.some(framework => 
    pageInfo.scripts.some(script => script.includes(framework))
  );
  
  // Check for dynamic indicators in HTML
  const hasDynamicHTML = dynamicIndicators.some(indicator => 
    pageInfo.html.includes(indicator)
  );
  
  // Check for AJAX calls
  const hasAjaxIndicators = pageInfo.scripts.some(script => 
    script.includes('XMLHttpRequest') || 
    script.includes('fetch(') || 
    script.includes('axios')
  );
  
  // Return true if any indicators are found
  return hasFrameworkScript || hasDynamicHTML || hasAjaxIndicators;
}

/**
 * Extract structured data from a page
 * @param {Object} pageInfo - Page information
 * @returns {Object} Extracted structured data
 */
function extractStructuredData(pageInfo) {
  const structuredData = {};
  
  // Extract JSON-LD
  try {
    const jsonLdElements = pageInfo.dom.querySelectorAll('script[type="application/ld+json"]');
    if (jsonLdElements.length > 0) {
      structuredData.jsonLd = Array.from(jsonLdElements).map(element => {
        try {
          return JSON.parse(element.textContent);
        } catch (e) {
          return null;
        }
      }).filter(data => data !== null);
    }
  } catch (e) {
    console.warn('Error extracting JSON-LD:', e);
  }
  
  // Extract Open Graph data
  try {
    const ogTags = pageInfo.dom.querySelectorAll('meta[property^="og:"]');
    if (ogTags.length > 0) {
      structuredData.openGraph = Array.from(ogTags).reduce((data, tag) => {
        const property = tag.getAttribute('property').replace('og:', '');
        const content = tag.getAttribute('content');
        if (property && content) {
          data[property] = content;
        }
        return data;
      }, {});
    }
  } catch (e) {
    console.warn('Error extracting Open Graph data:', e);
  }
  
  // Extract Twitter Card data
  try {
    const twitterTags = pageInfo.dom.querySelectorAll('meta[name^="twitter:"]');
    if (twitterTags.length > 0) {
      structuredData.twitterCard = Array.from(twitterTags).reduce((data, tag) => {
        const name = tag.getAttribute('name').replace('twitter:', '');
        const content = tag.getAttribute('content');
        if (name && content) {
          data[name] = content;
        }
        return data;
      }, {});
    }
  } catch (e) {
    console.warn('Error extracting Twitter Card data:', e);
  }
  
  // Extract microdata
  // A simplified implementation - a full implementation would be more complex
  try {
    const itemscopes = pageInfo.dom.querySelectorAll('[itemscope]');
    if (itemscopes.length > 0) {
      structuredData.microdata = Array.from(itemscopes).map(element => {
        const type = element.getAttribute('itemtype');
        const props = Array.from(element.querySelectorAll('[itemprop]')).reduce((data, prop) => {
          const name = prop.getAttribute('itemprop');
          const content = prop.textContent.trim();
          if (name && content) {
            data[name] = content;
          }
          return data;
        }, {});
        
        return { type, properties: props };
      });
    }
  } catch (e) {
    console.warn('Error extracting microdata:', e);
  }
  
  return structuredData;
}

/**
 * Extract page layout information
 * @param {Object} pageInfo - Page information
 * @returns {Object} Page layout information
 */
function extractPageLayout(pageInfo) {
  const layout = {
    sections: [],
    navigation: {},
    footer: {},
    sidebar: null
  };
  
  try {
    // Detect header/navigation
    const headerElements = [
      pageInfo.dom.querySelector('header'),
      pageInfo.dom.querySelector('nav'),
      pageInfo.dom.querySelector('.header'),
      pageInfo.dom.querySelector('.navigation'),
      pageInfo.dom.querySelector('#header'),
      pageInfo.dom.querySelector('#nav')
    ].filter(el => el !== null);
    
    if (headerElements.length > 0) {
      const navLinks = Array.from(headerElements[0].querySelectorAll('a')).map(a => ({
        text: a.textContent.trim(),
        href: a.getAttribute('href')
      })).filter(link => link.text && link.href);
      
      layout.navigation = {
        element: headerElements[0].tagName.toLowerCase(),
        links: navLinks
      };
    }
    
    // Detect main content sections
    const contentElements = [
      pageInfo.dom.querySelector('main'),
      pageInfo.dom.querySelector('article'),
      pageInfo.dom.querySelector('.content'),
      pageInfo.dom.querySelector('#content'),
      pageInfo.dom.querySelector('.main'),
      pageInfo.dom.querySelector('#main')
    ].filter(el => el !== null);
    
    if (contentElements.length > 0) {
      // Find sections within main content
      const sectionElements = contentElements[0].querySelectorAll('section, .section, [role="region"]');
      
      if (sectionElements.length > 0) {
        layout.sections = Array.from(sectionElements).map(section => {
          const headings = section.querySelectorAll('h1, h2, h3, h4, h5, h6');
          const heading = headings.length > 0 ? headings[0].textContent.trim() : null;
          
          return {
            heading,
            type: 'content-section'
          };
        });
      } else {
        layout.sections = [{ type: 'main-content', heading: null }];
      }
    }
    
    // Detect sidebar
    const sidebarElements = [
      pageInfo.dom.querySelector('aside'),
      pageInfo.dom.querySelector('.sidebar'),
      pageInfo.dom.querySelector('#sidebar'),
      pageInfo.dom.querySelector('[role="complementary"]')
    ].filter(el => el !== null);
    
    if (sidebarElements.length > 0) {
      layout.sidebar = {
        position: getElementPosition(sidebarElements[0], pageInfo.dom),
        links: Array.from(sidebarElements[0].querySelectorAll('a')).map(a => ({
          text: a.textContent.trim(),
          href: a.getAttribute('href')
        })).filter(link => link.text && link.href)
      };
    }
    
    // Detect footer
    const footerElements = [
      pageInfo.dom.querySelector('footer'),
      pageInfo.dom.querySelector('.footer'),
      pageInfo.dom.querySelector('#footer'),
      pageInfo.dom.querySelector('[role="contentinfo"]')
    ].filter(el => el !== null);
    
    if (footerElements.length > 0) {
      layout.footer = {
        links: Array.from(footerElements[0].querySelectorAll('a')).map(a => ({
          text: a.textContent.trim(),
          href: a.getAttribute('href')
        })).filter(link => link.text && link.href)
      };
    }
    
  } catch (e) {
    console.warn('Error extracting page layout:', e);
  }
  
  return layout;
}

/**
 * Determine element position relative to page
 * @param {Element} element - DOM element
 * @param {Document} dom - DOM document
 * @returns {string} Position ('left', 'right', 'top', 'bottom')
 */
function getElementPosition(element, dom) {
  try {
    const rect = element.getBoundingClientRect();
    const windowWidth = dom.documentElement.clientWidth;
    
    // Determine if element is on left or right side
    if (rect.left < windowWidth / 3) {
      return 'left';
    } else if (rect.right > (windowWidth * 2) / 3) {
      return 'right';
    }
    
    // If not clearly left or right, determine if top or bottom
    const windowHeight = dom.documentElement.clientHeight;
    if (rect.top < windowHeight / 2) {
      return 'top';
    } else {
      return 'bottom';
    }
  } catch (e) {
    return 'unknown';
  }
}

/**
 * Extract table data from a page
 * @param {Object} pageInfo - Page information
 * @returns {Array} Array of extracted tables
 */
function extractTables(pageInfo) {
  const tables = [];
  
  try {
    const tableElements = pageInfo.dom.querySelectorAll('table');
    
    tables.push(...Array.from(tableElements).map(table => {
      // Determine if table has headers
      const hasHeaders = table.querySelector('th') !== null;
      
      // Extract headers if they exist
      let headers = [];
      if (hasHeaders) {
        const headerRow = table.querySelector('thead tr') || table.querySelector('tr');
        if (headerRow) {
          headers = Array.from(headerRow.querySelectorAll('th')).map(th => th.textContent.trim());
          
          // If no th elements, try first row td elements
          if (headers.length === 0) {
            headers = Array.from(headerRow.querySelectorAll('td')).map(td => td.textContent.trim());
          }
        }
      }
      
      // Extract rows
      let rows = [];
      const rowElements = hasHeaders ? 
        table.querySelectorAll('tbody tr') : 
        table.querySelectorAll('tr');
      
      // Skip the first row if it contains headers and we're using the same selection for rows
      const startIndex = (hasHeaders && !table.querySelector('thead')) ? 1 : 0;
      
      for (let i = startIndex; i < rowElements.length; i++) {
        const row = rowElements[i];
        const cells = Array.from(row.querySelectorAll('td')).map(td => td.textContent.trim());
        
        if (cells.length > 0) {
          if (headers.length > 0) {
            // Create an object mapping headers to cell values
            const rowObject = {};
            headers.forEach((header, index) => {
              if (index < cells.length) {
                rowObject[header] = cells[index];
              }
            });
            rows.push(rowObject);
          } else {
            // Just use the array of cell values
            rows.push(cells);
          }
        }
      }
      
      return {
        headers,
        rows,
        hasHeaders
      };
    }));
    
  } catch (e) {
    console.warn('Error extracting tables:', e);
  }
  
  return tables;
}

// Export functions for use in the main crawler
if (typeof module !== 'undefined' && module.exports) {
  module.exports = {
    detectDynamicContent,
    extractStructuredData,
    extractPageLayout,
    extractTables,
    CRAWL_CONFIG
  };
}
