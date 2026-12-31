/* A page shown under the bar of the Studio does not repeat its title: the class is set before the page is drawn. */
if (window.parent !== window) document.documentElement.classList.add('is-inside');
