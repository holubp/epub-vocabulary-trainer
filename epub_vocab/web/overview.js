'use strict';

const bookPath = window.location.pathname;
document.getElementById('library-link').hidden = !bookPath.startsWith('/books/');
fetch(bookPath + 'api/book').then(async response => {
  if (!response.ok) throw new Error('The book is unavailable.');
  const book = await response.json();
  if (book.title) document.getElementById('overview-title').textContent = book.title;
}).catch(error => {
  document.getElementById('overview-title').textContent = error.message;
});
