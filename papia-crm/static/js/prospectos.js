// Nuevos prospectos: copiar mensaje, marcar Enviado, ver mensaje completo y filtros automáticos.
(function () {
  var cfg = document.getElementById('prConfig');

  function toast(text) {
    var el = document.createElement('div');
    el.className = 'pr-toast';
    el.textContent = text;
    document.body.appendChild(el);
    requestAnimationFrame(function () { el.classList.add('show'); });
    setTimeout(function () { el.classList.remove('show'); setTimeout(function () { el.remove(); }, 250); }, 1600);
  }

  function copy(text) {
    if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(text);
    var ta = document.createElement('textarea');
    ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
    document.body.appendChild(ta); ta.select();
    try { document.execCommand('copy'); } finally { ta.remove(); }
    return Promise.resolve();
  }

  function setCount(id, delta) {
    var el = document.getElementById(id);
    if (el) el.textContent = Math.max(0, parseInt(el.textContent, 10) + delta);
  }

  document.addEventListener('click', function (ev) {
    var btn = ev.target.closest('[data-copy]');
    if (btn) {
      ev.preventDefault();
      copy(btn.getAttribute('data-copy')).then(function () { toast('Mensaje copiado'); });
      return;
    }
    var msg = ev.target.closest('.pr-msg');
    if (msg) msg.classList.toggle('open');
  });

  document.addEventListener('change', function (ev) {
    var box = ev.target.closest('[data-sent]');
    if (box && cfg) {
      var row = box.closest('tr');
      var on = box.checked;
      box.disabled = true;
      fetch(cfg.dataset.url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRF': cfg.dataset.csrf },
        body: JSON.stringify({ clave: row.dataset.clave, enviado: on })
      }).then(function (r) {
        if (!r.ok) throw new Error(r.status);
        return r.json();
      }).then(function (data) {
        row.classList.toggle('is-sent', on);
        setCount('prPendientes', on ? -1 : 1);
        setCount('prEnviados', on ? 1 : -1);
        var badge = document.querySelector('[data-prospectos-badge]');
        if (badge) { badge.textContent = data.pendientes; badge.hidden = !data.pendientes; }
        toast(on ? 'Marcado como enviado' : 'Vuelve a Por escribir');
      }).catch(function () {
        box.checked = !on;
        toast('No se pudo guardar. Recarga la página.');
      }).finally(function () { box.disabled = false; });
      return;
    }
    if (ev.target.matches('[data-autosubmit]')) ev.target.form.submit();
  });

  document.addEventListener('keydown', function (ev) {
    if (ev.key === 'Enter' && ev.target.classList.contains('pr-msg')) ev.target.classList.toggle('open');
  });
})();
