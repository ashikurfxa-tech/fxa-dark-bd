(function () {
  "use strict";
  var $ = function (s, r) { return (r || document).querySelector(s); };

  /* ---- slide-in menu (three dots) ---- */
  var btn = $("#menuBtn"), panel = $("#panel"), overlay = $("#overlay"), closeBtn = $("#panelClose");
  function setPanel(open) {
    if (!panel) return;
    panel.classList.toggle("open", open);
    panel.setAttribute("aria-hidden", open ? "false" : "true");
    btn.setAttribute("aria-expanded", open ? "true" : "false");
    document.body.classList.toggle("lock", open);
    if (open) { overlay.hidden = false; requestAnimationFrame(function () { overlay.classList.add("show"); }); panel.focus(); }
    else { overlay.classList.remove("show"); setTimeout(function () { overlay.hidden = true; }, 250); btn.focus(); }
  }
  if (btn && panel) {
    btn.addEventListener("click", function () { setPanel(!panel.classList.contains("open")); });
    closeBtn.addEventListener("click", function () { setPanel(false); });
    overlay.addEventListener("click", function () { setPanel(false); });
    document.addEventListener("keydown", function (e) { if (e.key === "Escape" && panel.classList.contains("open")) setPanel(false); });
  }

  /* ---- confirm dialogs ---- */
  document.addEventListener("submit", function (e) {
    var msg = e.target.getAttribute && e.target.getAttribute("data-confirm");
    if (msg && !window.confirm(msg)) e.preventDefault();
  });
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest("[data-confirm-btn]");
    if (b && !window.confirm(b.getAttribute("data-confirm-btn"))) e.preventDefault();
  });

  /* ---- typed prompt on the homepage ---- */
  var typed = $("#typed");
  if (typed && !window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    var full = typed.getAttribute("data-text") || "", i = 0;
    typed.textContent = "$ ";
    (function tick() { if (i <= full.length) { typed.textContent = "$ " + full.slice(0, i++); setTimeout(tick, 55); } })();
  }

  /* ---- subtle matrix rain ---- */
  var cv = $("#rain");
  if (cv && !window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    var ctx = cv.getContext("2d"), cols, drops, size = 16, chars = "01FXADRKBD<>/{}#$", last = 0;
    var resize = function () {
      cv.width = window.innerWidth; cv.height = window.innerHeight;
      cols = Math.ceil(cv.width / size); drops = [];
      for (var c = 0; c < cols; c++) drops.push(Math.random() * -50);
    };
    resize(); window.addEventListener("resize", resize);
    (function frame(t) {
      if (!document.hidden && t - last > 70) {
        last = t;
        ctx.fillStyle = "rgba(2,4,3,.12)"; ctx.fillRect(0, 0, cv.width, cv.height);
        ctx.fillStyle = "#00ff88"; ctx.font = size + "px monospace";
        for (var c = 0; c < cols; c++) {
          ctx.fillText(chars.charAt(Math.floor(Math.random() * chars.length)), c * size, drops[c] * size);
          if (drops[c] * size > cv.height && Math.random() > 0.975) drops[c] = 0;
          drops[c]++;
        }
      }
      requestAnimationFrame(frame);
    })(0);
  }

  /* ---- admin upload form: category hint + progress bar ---- */
  var form = $("#uploadForm");
  if (form) {
    var sel = $("#catSel"), hint = $("#extHint"), base = hint ? hint.textContent : "";
    var upd = function () {
      var o = sel.options[sel.selectedIndex], ex = o && o.getAttribute("data-exts");
      if (hint) hint.textContent = base + (ex ? " Allowed: ." + ex.split(",").join(", .") : "");
      var fi = $("#fileInput"); if (fi && ex) fi.setAttribute("accept", "." + ex.split(",").join(",."));
    };
    sel.addEventListener("change", upd); upd();
    form.addEventListener("submit", function (e) {
      if (!window.XMLHttpRequest || !window.FormData) return;
      e.preventDefault();
      var err = $("#uploadErr"), prog = $("#progress"), bar = $("#bar"), pct = $("#pct"), sb = $("#submitBtn");
      err.hidden = true; prog.hidden = false; sb.disabled = true; sb.textContent = "Uploading...";
      var xhr = new XMLHttpRequest();
      xhr.open("POST", form.action || window.location.href);
      xhr.setRequestHeader("X-Requested-With", "fetch");
      xhr.upload.onprogress = function (ev) {
        if (ev.lengthComputable) { var p = Math.round(ev.loaded / ev.total * 100); bar.value = p; pct.textContent = p + "%"; if (p >= 100) sb.textContent = "Processing..."; }
      };
      var fail = function (m) { err.textContent = m; err.hidden = false; prog.hidden = true; sb.disabled = false; sb.textContent = "Try again"; };
      xhr.onload = function () {
        var d = {}; try { d = JSON.parse(xhr.responseText); } catch (x) {}
        if (xhr.status >= 200 && xhr.status < 300 && d.redirect) window.location.href = d.redirect;
        else fail(d.error || ("Upload failed (" + xhr.status + ")."));
      };
      xhr.onerror = function () { fail("Network error - the upload was interrupted."); };
      xhr.send(new FormData(form));
    });
  }
})();
