for (const b of document.querySelectorAll('.copy')) b.addEventListener('click', async () => {
  try { await navigator.clipboard.writeText(b.nextElementSibling.textContent); b.textContent = '已复制'; }
  catch { b.textContent = '请手动复制'; }
  setTimeout(() => b.textContent = '复制', 1600);
});
