'use strict';

const libraryStatus = document.getElementById('library-status');
const books = document.getElementById('library-books');

fetch('/api/library').then(async response => {
  if (!response.ok) throw new Error('The library is unavailable.');
  const { books: entries, unmatched } = await response.json();
  for (const entry of entries) {
    const row = document.createElement('li');
    const link = document.createElement('a');
    const details = document.createElement('span');
    link.href = entry.path;
    link.textContent = entry.name;
    details.textContent = [entry.source_language.toUpperCase() + ' → ' + entry.base_language.toUpperCase(),
                           entry.revision].join(' · ');
    row.append(link, details);
    books.append(row);
  }
  const messages = [];
  if (!entries.length) messages.push('No prepared books found.');
  if (unmatched) messages.push(unmatched + (unmatched === 1 ? ' unmatched file.' : ' unmatched files.'));
  libraryStatus.textContent = messages.join(' ');
}).catch(error => {
  libraryStatus.textContent = error.message;
});
