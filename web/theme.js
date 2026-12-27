// The page's theme: ?theme=light or ?theme=dark, else the system's. #theme flips it and keeps the choice in the address.
// Loaded in <head>, so the page doesn't flash the other theme.
{
  const root = document.documentElement;
  const asked = new URLSearchParams(location.search).get('theme');
  if (asked === 'light' || asked === 'dark') root.dataset.theme = asked;
  addEventListener('DOMContentLoaded', () => {
    const button = document.getElementById('theme');
    const system = matchMedia('(prefers-color-scheme: dark)');
    const dark = () => root.dataset.theme ? root.dataset.theme === 'dark' : system.matches;
    const label = () => { button.textContent = dark() ? 'Light mode' : 'Dark mode'; };
    button.onclick = () => {
      root.dataset.theme = dark() ? 'light' : 'dark';
      const url = new URL(location.href);
      url.searchParams.set('theme', root.dataset.theme);
      history.replaceState(null, '', url);
      label();
    };
    system.onchange = label;
    label();
  });
}
