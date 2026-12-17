// Lucide glyphs, distributed under vendor/lucide/LICENSE.
const glyph = {
  X: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path d="M18 6 6 18"/><path d="m6 6 12 12"/></svg>',
  RefreshCw: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"/><path d="M8 16H3v5"/></svg>',
  ArrowUpRight: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path d="M7 7h10v10"/><path d="M7 17 17 7"/></svg>',
  CircleCheck: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="m9 12 2 2 4-4"/></svg>',
  Clock3: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="M12 6v6h4"/></svg>',
  CircleAlert: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><line x1="12" x2="12" y1="8" y2="12"/><line x1="12" x2="12.01" y1="16" y2="16"/></svg>',
  RotateCcw: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/></svg>',
  ChevronDown: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>',
  Download: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path d="M12 15V3"/><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="m7 10 5 5 5-5"/></svg>',
  LoaderCircle: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path d="M21 12a9 9 0 1 1-6.219-8.56"/></svg>',
  ArrowUpCircle: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="m16 12-4-4-4 4"/><path d="M12 16V8"/></svg>',
};

const issues = {
  channel: "Connect DocPin to stable in Codex to check for updates.",
  profile: "This Codex profile has changed. Choose your update preference again.",
  verification: "The release could not be verified. Your version is unchanged.",
  check: "Couldn’t verify the latest release. Your version is unchanged.",
  prepare: "Couldn’t prepare the update. Check available space and Docker.",
  expired: "The release needs to be checked again before installation.",
  license: "The license has changed. Review the release in Codex before updating.",
};

function checkedAt(seconds) {
  if (!seconds) return "Not checked yet";
  const age = Math.max(0, Math.floor((Date.now() / 1000 - seconds) / 60));
  if (!age) return "Last checked just now";
  if (age < 60) return `Last checked ${age} minute${age === 1 ? "" : "s"} ago`;
  return "Last checked " + new Date(seconds * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

function statusText(data, reconnecting) {
  const version = data.offer?.version;
  if (reconnecting) return ["LoaderCircle", "Reconnecting to DocPin…"];
  if (!data.online) return ["CircleAlert", "Update manager unavailable. Reopen DocPin from the latest plugin."];
  switch (data.phase) {
    case "checking": return ["LoaderCircle", "Checking for updates…"];
    case "preparing": return ["LoaderCircle", `Preparing DocPin ${version}…`];
    case "waiting": return ["Clock3", data.reason === "research"
      ? "Waiting for research to finish"
      : data.reason === "editing" ? "Ready when all tabs are idle" : "Checking for active work…"];
    case "current": return ["CircleCheck", "Up to date"];
    case "updated": return ["CircleCheck", "Update complete"];
    case "restored": return ["RotateCcw", `Version ${version} didn’t start. Previous version restored.`];
    case "available": return data.retry
      ? ["RotateCcw", `Automatic retry paused for ${version}`]
      : ["ArrowUpCircle", `Version ${version} available`];
    case "error": return ["CircleAlert", issues[data.issue] || issues.check];
    default: return null;
  }
}

function token() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), n => n.toString(16).padStart(2, "0")).join("");
}

// The clear center transmits the dialog surface.
const updateDopin = `
  <svg class="updates-dopin" viewBox="0 0 192 192" width="44" height="44" aria-hidden="true" focusable="false">
    <defs>
      <path id="dp-body" d="M99 177C51 180 9 143 9 95C9 53 39 21 80 21C110 21 141 44 147 80C151 99 139 112 119 122C93 135 84 157 99 177Z"/>
      <path id="dp-flipper" d="M50 118C64 125 61 151 18 168C17 148 33 124 50 118Z"/>
      <path id="dp-tusk" d="M112 54Q124 39 183 15Q164 42 137 68C127 79 105 65 112 54Z"/>
      <clipPath id="dp-volume"><use href="#dp-body"/></clipPath>
      <clipPath id="dp-wing"><use href="#dp-flipper"/></clipPath>
      <clipPath id="dp-point"><use href="#dp-tusk"/></clipPath>
      <radialGradient id="dp-contact">
        <stop stop-color="#0a0e12" stop-opacity=".37"/>
        <stop offset="1" stop-color="#0a0e12" stop-opacity="0"/>
      </radialGradient>
      <radialGradient id="dp-clear" gradientUnits="userSpaceOnUse" cx="85" cy="91" r="82" fx="99" fy="83">
        <stop stop-color="white" stop-opacity="0"/>
        <stop offset=".34" stop-color="white" stop-opacity=".048"/>
        <stop offset=".72" stop-color="#60707b" stop-opacity=".22"/>
        <stop offset="1" stop-color="#10202d" stop-opacity=".52"/>
      </radialGradient>
      <radialGradient id="dp-lens" gradientUnits="userSpaceOnUse" cx="103" cy="84" r="68">
        <stop stop-color="white" stop-opacity="0"/>
        <stop offset=".66" stop-color="white" stop-opacity=".04"/>
        <stop offset=".9" stop-color="white" stop-opacity=".24"/>
        <stop offset="1" stop-color="white" stop-opacity="0"/>
      </radialGradient>
      <linearGradient id="dp-bevel" gradientUnits="userSpaceOnUse" x1="21" y1="42" x2="70" y2="110">
        <stop stop-color="#131d24" stop-opacity=".83"/>
        <stop offset=".18" stop-color="white" stop-opacity=".68"/>
        <stop offset=".39" stop-color="#0b1823" stop-opacity=".62"/>
        <stop offset=".57" stop-color="#27333e" stop-opacity=".14"/>
        <stop offset=".87" stop-color="white" stop-opacity=".81"/>
        <stop offset="1" stop-color="#0e1c25" stop-opacity=".34"/>
      </linearGradient>
      <linearGradient id="dp-sky" x1=".24" y1=".02" x2=".49" y2=".93">
        <stop stop-color="white" stop-opacity=".95"/>
        <stop offset=".49" stop-color="white" stop-opacity=".24"/>
        <stop offset="1" stop-color="white" stop-opacity="0"/>
      </linearGradient>
      <linearGradient id="dp-return" gradientUnits="userSpaceOnUse" x1="74" y1="134" x2="98" y2="157">
        <stop stop-color="#101c27" stop-opacity=".04"/>
        <stop offset=".36" stop-color="#1d2b36" stop-opacity=".46"/>
        <stop offset=".51" stop-color="white" stop-opacity=".97"/>
        <stop offset=".69" stop-color="#131e27" stop-opacity=".35"/>
        <stop offset="1" stop-color="white" stop-opacity=".9"/>
      </linearGradient>
      <linearGradient id="dp-cut" gradientUnits="userSpaceOnUse" x1="140" y1="34" x2="155" y2="55">
        <stop stop-color="#111d26" stop-opacity=".91"/>
        <stop offset=".23" stop-color="white" stop-opacity=".79"/>
        <stop offset=".56" stop-color="white" stop-opacity=".04"/>
        <stop offset=".76" stop-color="#192333" stop-opacity=".55"/>
        <stop offset="1" stop-color="white" stop-opacity=".93"/>
      </linearGradient>
      <linearGradient id="dp-fin" href="#dp-cut" x1="24" x2="47" y1="137" y2="154"/>
      <radialGradient id="dp-eye" cx=".36" cy=".25" r=".81">
        <stop stop-color="#61717e"/><stop offset=".52" stop-color="#121c23"/>
        <stop offset=".84" stop-color="#070c14"/><stop offset="1" stop-color="#587989"/>
      </radialGradient>
    </defs>
    <g stroke-linecap="round" stroke-linejoin="round">
      <ellipse cx="74" cy="177" rx="61" ry="10" fill="url(#dp-contact)"/>
      <ellipse cx="35" cy="169" rx="29" ry="6" fill="url(#dp-contact)"/>
      <path d="M38 173Q63 181 99 176L113 182Q77 185 38 173" fill="white" opacity=".44"/>
      <use href="#dp-body" fill="url(#dp-clear)" stroke="url(#dp-bevel)" stroke-width="2.4"/>
      <g clip-path="url(#dp-volume)">
        <path d="M10 97C8 35 74-8 132 45L108 49C64 29 34 70 37 100L55 142L23 124Z" fill="url(#dp-bevel)"/>
        <path d="M13 109C9 57 43 24 79 24L54 41L29 79L26 118Z" fill="white" opacity=".64"/>
        <path d="M11 95C12 54 46 21 85 23C47 26 22 57 23 67L19 102Z" fill="#15212e" opacity=".65"/>
        <path d="M18 79Q24 25 84 23Q48 26 29 67L25 93Z" fill="white"/>
        <path d="M28 74C49 30 92 20 121 53Q80 27 45 77L32 115Z" fill="#0e1b27" opacity=".36"/>
        <path d="M34 95Q44 37 107 46C67 52 68 75 41 100Z" fill="url(#dp-sky)"/>
        <path d="M26 117Q23 53 77 36L64 46C38 60 31 87 34 106Z" fill="white" opacity=".93"/>
        <path d="M38 52Q74 7 123 42L103 36Q60 28 38 52Z" fill="white"/>
        <path d="M76 31Q101 28 119 46L97 41Z" fill="#101925" opacity=".74"/>
        <path d="M38 103C28 52 81 16 125 48L143 90Q122 137 66 143Z" fill="url(#dp-lens)"/>
        <path d="M41 88C47 52 72 41 109 47Q81 50 63 76L48 102Z" fill="url(#dp-sky)" opacity=".5"/>
        <path d="M46 116Q69 136 125 102Q93 130 71 141Z" fill="#202d37" opacity=".105"/>
        <path d="M11 87Q16 147 80 139L101 178Q21 182 11 87Z" fill="url(#dp-bevel)"/>
        <path d="M14 101Q39 164 91 173L72 143L51 137L25 111Z" fill="#0e1822" opacity=".21"/>
        <path d="M14 105Q33 164 89 175C50 176 17 143 14 105Z" fill="white" opacity=".88"/>
        <path d="M146 69C166 111 93 127 104 180L58 165L61 140Q73 121 111 113Q150 107 138 67Z" fill="url(#dp-return)"/>
        <path d="M61 141Q81 121 115 116L83 138L81 160Z" fill="url(#dp-sky)" opacity=".51"/>
        <path d="M67 149Q77 112 135 106C100 122 86 116 67 149Z" fill="white" opacity=".87"/>
        <path d="M95 173L81 160C76 133 111 118 132 109Q81 138 95 173Z" fill="#0c1521" opacity=".61"/>
        <path d="M146 80Q154 106 116 121Q81 137 98 177C72 140 113 121 123 116Q146 104 146 80Z" fill="white"/>
        <path d="M52 147L74 154L91 174Q69 162 52 147Z" fill="white" opacity=".77"/>
        <path d="M53 134C86 147 82 112 121 115Q85 121 74 156Z" fill="url(#dp-sky)" opacity=".66"/>
        <path d="M57 149L78 168L73 142Z" fill="white" opacity=".31"/>
        <path d="M116 61L143 72L143 96Q135 69 116 61Z" fill="white" opacity=".75"/>
        <path d="M139 85Q131 67 109 66L116 76L135 87Z" fill="url(#dp-sky)" opacity=".59"/>
        <g data-face="24 89 -.08 .02">
          <path d="M12 69L28 82L34 123L17 108Z" fill="#091421" opacity=".68"/>
          <path d="M15 64Q9 100 22 123L29 107L23 84L28 60Z" fill="white"/>
          <path d="M25 66L30 112L34 100Z" fill="white"/>
          <g data-prism="">
            <path d="M26 81L32 105L28 110Z" fill="#60ecff"/>
            <path d="M29 105L31 87L34 102Z" fill="#ff9c89"/>
          </g>
        </g>
        <g data-face="44 50 -.13 .14">
          <path d="M19 78L40 43L77 30L47 61Z" fill="#10202c" opacity=".62"/>
          <path d="M18 87Q26 35 74 28L48 47L36 69Z" fill="white"/>
          <path d="M34 82Q44 49 68 46Q49 55 34 82Z" fill="white"/>
        </g>
        <g data-face="78 35 .08 .22">
          <path d="M44 44Q76 20 114 43L100 53Q71 37 44 44Z" fill="#0c1523" opacity=".62"/>
          <path d="M36 49Q77 7 119 42Q73 27 50 49Z" fill="white"/>
          <path d="M49 71Q64 40 97 46L68 58Z" fill="white" opacity=".92"/>
          <g data-prism="">
            <path d="M67 35L80 32L99 35L85 38Z" fill="#ffc187"/>
            <path d="M66 34L85 37L98 34L88 32Z" fill="#78ecff"/>
          </g>
        </g>
        <g data-face="118 49 .05 -.11">
          <path d="M88 23Q137 34 145 80Q129 54 104 51Z" fill="white"/>
          <path d="M88 25L107 43L136 57Z" fill="#273545" opacity=".66"/>
        </g>
        <g data-face="137 94 .17 -.03">
          <path d="M129 59Q163 84 131 110L140 85Z" fill="#081422" opacity=".7"/>
          <path d="M136 60Q161 98 127 111L140 94L135 79Z" fill="white"/>
          <path d="M140 99Q134 117 98 124L115 111Z" fill="white"/>
        </g>
        <g data-face="83 142 .06 -.21">
          <path d="M51 156Q77 122 103 121L81 162L74 166Z" fill="#0a121d" opacity=".72"/>
          <path d="M67 161L66 142Q80 120 107 119L87 135L80 147L88 169Z" fill="white"/>
          <path d="M51 136L78 159L56 147Z" fill="white"/>
        </g>
        <g data-face="100 126 .28 .02">
          <path d="M82 151Q85 113 142 105L99 130Z" fill="white"/>
          <path d="M81 160L91 127L108 123L90 143Z" fill="#0a1b26" opacity=".62"/>
        </g>
      </g>
      <use href="#dp-flipper" fill="url(#dp-fin)" stroke="url(#dp-bevel)" stroke-width="2.5"/>
      <g clip-path="url(#dp-wing)">
        <path d="M17 168Q17 130 52 116L41 134Z" fill="#0b1320" opacity=".63"/>
        <path d="M21 161Q27 131 51 120L32 144Z" fill="white"/>
        <path d="M23 162L49 122L45 144Z" fill="var(--surface)" opacity=".73"/>
        <path d="M19 168L42 141L54 126L50 149Z" fill="#18202b" opacity=".55"/>
        <path d="M26 151L50 118L60 127L44 135Z" fill="white" opacity=".61"/>
        <path d="M20 166L45 147L54 127Q57 151 20 166Z" fill="white" opacity=".88"/>
        <g data-face="37 143 -.08 -.21">
          <path d="M19 164L42 125L57 120L38 143Z" fill="white"/>
          <path d="M25 164L45 136L52 126L47 148Z" fill="#132337" opacity=".86"/>
          <path d="M17 168L46 144L34 158Z" fill="white"/>
          <g data-prism="">
            <path d="M22 164L43 140L36 155Z" fill="#76e8ff"/>
            <path d="M21 165L36 154L43 144L39 155Z" fill="#ffafb5"/>
          </g>
        </g>
      </g>
      <use href="#dp-tusk" fill="url(#dp-cut)" stroke="url(#dp-bevel)" stroke-width="2.3"/>
      <g clip-path="url(#dp-point)">
        <path d="M109 54L179 14L144 37L111 62Z" fill="#142330" opacity=".47"/>
        <path d="M110 55L177 18L155 34L114 64Z" fill="white"/>
        <path d="M111 62L150 42L135 65L124 69Z" fill="url(#dp-sky)"/>
        <path d="M112 65L138 57L181 16L133 73Z" fill="#10202b" opacity=".56"/>
        <path d="M115 67L137 61L173 25L135 68Z" fill="white" opacity=".93"/>
        <path d="M125 43L126 58L140 65L131 53Z" fill="#111f2a" opacity=".56"/>
        <path d="M144 33L147 46L155 49L150 42Z" fill="white"/>
        <g data-face="146 42 .13 .2">
          <path d="M116 51L184 13L137 60Z" fill="#101c29" opacity=".64"/>
          <path d="M113 60L184 13L147 46L125 64Z" fill="white"/>
          <path d="M134 65L145 50L173 25Z" fill="white"/>
          <g data-prism="">
            <path d="M142 49L179 18L151 47Z" fill="#5adefd"/>
            <path d="M144 52L178 19L154 48Z" fill="#f5a1e9"/>
          </g>
        </g>
      </g>
      <path d="M68 76Q73 67 82 71" stroke="var(--ink)" stroke-width="4.6" fill="none"/>
      <ellipse cx="81" cy="90" rx="12.4" ry="13.5" fill="url(#dp-eye)" stroke="#effbff" stroke-width="2.6"/>
      <circle cx="77" cy="85" r="4" fill="white"/>
      <path d="M110 98Q117 110 134 103" stroke="var(--surface)" stroke-width="8" fill="none" opacity=".76"/>
      <path d="M110 97Q117 109 134 102" stroke="var(--ink)" stroke-width="5.5" fill="none"/>
    </g>
  </svg>`;

function dopinLight(dialog) {
  const glass = dialog.querySelector(".updates-dopin");
  const canMove = matchMedia("(hover: hover) and (pointer: fine) and (prefers-reduced-motion: no-preference)");
  // Each cut has a center and a unit normal's x/y. Reflect the front-facing
  // view vector about that normal to find the direction that catches light.
  const cuts = Array.from(glass.querySelectorAll("[data-face]"), face => {
    const [x, y, nx, ny] = face.dataset.face.split(" ").map(Number);
    const nz = Math.sqrt(1 - nx * nx - ny * ny);
    return { face, x, y, rx: 2 * nx * nz, ry: 2 * ny * nz, rz: 2 * nz * nz - 1,
      prism: face.querySelector("[data-prism]") };
  });
  let frame = 0;
  let lit = false;

  function illuminate(x, y, intensity) {
    const height = 104;
    let edge = null;
    let peak = .32;
    for (const { face, x: cx, y: cy, rx, ry, rz, prism } of cuts) {
      const dx = x - cx, dy = y - cy;
      const distance = Math.hypot(dx, dy, height);
      const alignment = (dx * rx + dy * ry + height * rz) / distance;
      const power = intensity * Math.pow(Math.max(0, alignment), 36) * height / distance;
      face.style.opacity = power.toFixed(3);
      if (prism && power > peak) {
        edge = prism;
        peak = power;
      }
    }
    for (const { prism } of cuts) {
      if (prism) prism.style.opacity = prism === edge ? ".64" : "0";
    }
    lit = true;
  }

  function rest() {
    cancelAnimationFrame(frame);
    frame = 0;
    if (!lit) return;
    for (const { face, prism } of cuts) {
      face.style.removeProperty("opacity");
      prism?.style.removeProperty("opacity");
    }
    lit = false;
  }

  function follow(event) {
    if (!canMove.matches || event.pointerType !== "mouse" || event.target.closest("button, a, summary, label")) {
      return rest();
    }
    if (!event.target.closest(".updates-release")) return rest();
    const box = glass.getBoundingClientRect();
    const x = 192 * (event.clientX - box.left) / box.width;
    const y = 192 * (event.clientY - box.top) / box.height;
    const distance = Math.hypot(x - 96, y - 96);
    if (distance >= 158) return rest();
    cancelAnimationFrame(frame);
    illuminate(x, y, Math.min(1, (158 - distance) / 62));
  }

  dialog.addEventListener("pointermove", follow);
  dialog.addEventListener("pointerleave", rest);
  dialog.addEventListener("pointerdown", event => {
    if (event.pointerType !== "mouse") rest();
  });
  dialog.addEventListener("close", () => { if (!dialog.open) rest(); });
  window.addEventListener("blur", rest);
  canMove.addEventListener("change", rest);
  return event => {
    rest();
    if (!canMove.matches || event.pointerType === "touch") return;
    const start = performance.now();
    function enter(now) {
      const t = Math.max(0, (now - start) / 860);
      if (t >= 1) return rest();
      illuminate(252 * t - 30, 106 - 38 * t, Math.min(1, t * 6, (1 - t) * 6));
      frame = requestAnimationFrame(enter);
    }
    frame = requestAnimationFrame(enter);
  };
}

function shell() {
  const dialog = document.createElement("dialog");
  dialog.id = "app-updates-dialog";
  dialog.setAttribute("aria-labelledby", "app-updates-title");
  dialog.innerHTML = `
    <header>
      <h2 id="app-updates-title">DocPin updates</h2>
      <button type="button" data-action="close" aria-label="Close" autofocus>${glyph.X}</button>
    </header>
    <div class="updates-body">
      <div class="updates-release">
        ${updateDopin}
        <div>
          <strong data-version></strong>
          <p data-checked></p>
        </div>
        <a data-notes target="_blank" rel="noopener noreferrer">What’s new ${glyph.ArrowUpRight}</a>
      </div>
      <div class="updates-state" role="status" aria-live="polite" hidden>
        <span data-state-icon></span><span data-state></span>
      </div>
      <details hidden>
        <summary>${glyph.ChevronDown} Release details</summary>
        <div><span data-release></span><span>SHA-256</span><code></code></div>
      </details>
      <fieldset>
        <legend>Update preferences</legend>
        <label>
          <input type="radio" name="update-mode" value="auto">
          <span><strong>Automatically update</strong><small>Install stable releases and restart when DocPin is idle.</small></span>
        </label>
        <label>
          <input type="radio" name="update-mode" value="notify">
          <span><strong>Notify me when updates are available</strong><small>Check automatically and let me choose when to install.</small></span>
        </label>
        <label>
          <input type="radio" name="update-mode" value="manual">
          <span><strong>Manual updates</strong><small>Check only when I ask.</small></span>
        </label>
      </fieldset>
      <p data-error role="alert" hidden></p>
    </div>
    <footer>
      <button type="button" data-action="skip" hidden>Skip this version</button>
      <button type="button" data-action="later" hidden>Later</button>
      <button type="button" data-action="discard" hidden>Cancel</button>
      <button type="button" data-action="cancel" hidden>Cancel update</button>
      <button type="button" data-action="check" class="updates-main">${glyph.RefreshCw} Check for updates</button>
      <button type="button" data-action="install" class="updates-main" hidden>${glyph.Download} <span>Update</span></button>
      <button type="button" data-action="policy" class="updates-main" hidden>Save preference</button>
      <button type="button" data-action="done" class="updates-main" hidden>Done</button>
    </footer>`;
  const toast = document.createElement("div");
  toast.id = "app-updates-toast";
  toast.hidden = true;
  toast.innerHTML = `<button type="button" data-open>${glyph.CircleAlert}<span role="status"></span></button>
    <button type="button" aria-label="Dismiss" data-dismiss>${glyph.X}</button>`;
  document.body.append(dialog);
  document.querySelector(".topbar").append(toast);
  return { dialog, toast };
}

async function request(body, watch) {
  const response = await fetch("/api/app-updates", {
    method: body ? "POST" : "GET", cache: "no-store", credentials: "same-origin",
    headers: body ? { "Content-Type": "application/json", "X-DocPin-Updates": "1" } : {},
    body: body ? JSON.stringify(body) : undefined,
    signal: watch?.signal ?? AbortSignal.timeout(8000),
    keepalive: body?.action === "leave",
  });
  if (!response.ok) throw new Error(String(response.status));
  if (watch) {
    const reader = response.body.getReader();
    watch.connected();
    while (!(await reader.read()).done) { /* Drain the loopback keepalive. */ }
    return;
  }
  return response.json();
}

function draftSocket(instance, client) {
  return new WebSocket("ws://" + location.host + "/api/app-updates",
    "docpin-draft." + instance + "." + client);
}

async function holdDraft(instance, client, signal, connected) {
  if (navigator.locks && typeof Worker === "function" && typeof BroadcastChannel === "function") {
    const lock = token();
    try {
      await navigator.locks.request("docpin-edit-" + lock, { signal }, async () => {
        if (signal.aborted) return;
        const startup = new AbortController();
        const path = "/assets/app-draft-watch.js";
        let shared, standby, timer, suspended;
        // A frozen renderer cannot take over the shared stream if the
        // leader crashes. Hold a passive lease only for the suspension.
        function suspend() {
          if (!suspended && !signal.aborted && typeof WebSocket === "function") {
            try { suspended = draftSocket(instance, client); } catch { /* Keep the group watch. */ }
          }
        }
        function resume() {
          suspended?.close();
          suspended = null;
        }
        document.addEventListener("freeze", suspend, { signal });
        document.addEventListener("resume", resume, { signal });
        try {
          await new Promise(resolve => {
            signal.addEventListener("abort", resolve, { once: true });
            function observe({ data }) {
              if (data === "ready") {
                clearTimeout(timer);
                startup.abort();
              } else if (typeof data === "string" && /^[a-f0-9]{32}$/.test(data)) {
                connected(data);
              }
            }
            // A slow script load must not send every tab to its own HTTP
            // stream. Temporarily participate in the same election in-page.
            async function bridge() {
              try {
                await navigator.locks.request("docpin-stream-" + instance, { signal: startup.signal }, () =>
                  request({ action: "watch-editors", instance, client },
                    { signal: startup.signal, connected: () => connected(client) }));
              } catch { /* Hand off on worker readiness or reconnect after an interruption. */ }
              if (!startup.signal.aborted) timer = setTimeout(bridge, 1000);
            }
            timer = setTimeout(bridge, 8000);
            if (typeof SharedWorker === "function") {
              try {
                shared = new SharedWorker(path, { name: instance });
                shared.port.onmessage = observe;
                shared.port.postMessage(lock);
              } catch { /* The document's worker can also own the stream. */ }
            }
            standby = new Worker(path, { name: instance });
            standby.onmessage = observe;
            standby.postMessage(lock);
          });
        } finally {
          resume();
          document.removeEventListener("freeze", suspend);
          document.removeEventListener("resume", resume);
          clearTimeout(timer);
          startup.abort();
          shared?.port.close();
          standby?.terminate();
        }
      });
      return;
    } catch { /* Restricted browser contexts can still use a dedicated watch. */ }
  }
  // A suspended tab cannot process an HTTP capacity rejection and then
  // establish a second lease. Start its passive socket in the edit event.
  if (!signal.aborted && typeof WebSocket === "function") {
    const opened = await new Promise(resolve => {
      const socket = draftSocket(instance, client);
      let ready = false;
      const close = () => socket.close();
      signal.addEventListener("abort", close, { once: true });
      socket.onopen = () => {
        ready = true;
        if (!signal.aborted) connected(null);
      };
      socket.onclose = () => {
        signal.removeEventListener("abort", close);
        resolve(ready);
      };
    }).catch(() => false);
    if (opened) return;
  }
  // Browsers that prohibit WebSockets still have the bounded HTTP fallback.
  if (!signal.aborted) await request({ action: "watch-draft", instance, client }, { signal, connected: () => connected(null) });
}

export async function mountUpdates({ button, busy, hasDraft, handoff, identify }) {
  let data;
  // A restarting local API can be unavailable longer than the first page load.
  // Retry only this local read. Never resubmit an update command.
  const delays = [1000, 4000, 12000, 30000, 60000];
  for (let attempt = 0; ; attempt++) {
    try {
      data = await request();
      break;
    } catch (error) {
      if (["401", "403", "404"].includes(error.message)) return;
      await new Promise(resolve => {
        const listeners = new AbortController();
        const timer = setTimeout(wake, delays[Math.min(attempt, delays.length - 1)]);
        function wake() {
          clearTimeout(timer);
          listeners.abort();
          resolve();
        }
        window.addEventListener("online", wake, { signal: listeners.signal });
        document.addEventListener("visibilitychange", () => {
          if (!document.hidden) wake();
        }, { signal: listeners.signal });
      });
    }
  }
  if (!data?.enabled) return;
  const { dialog, toast } = shell();
  const illuminate = dopinLight(dialog);
  let client = token();
  const find = query => dialog.querySelector(query);
  const radios = Array.from(dialog.querySelectorAll('input[name="update-mode"]'));
  const stateBox = find(".updates-state");
  const message = find("[data-state]");
  const toastStatus = toast.querySelector("[role=status]");
  const error = find("[data-error]");
  const preference = find("fieldset");
  let selected = data.mode;
  let changed = false;
  let submitting = false;
  let reconnecting = false;
  let readerOnline = false;
  let showingRestart = false;
  let reopenRequired = false;
  let sleeping = false;
  let lastInput = 0;
  let pingTimer, toastTimer, toastKey;
  let serial = 0;
  let lastBusy;
  let sequence = 0;
  let watch, editorGroup = null, retryWatchAt = 0;
  button.hidden = false;
  button.setAttribute("aria-controls", dialog.id);

  function open(event) {
    toast.hidden = true;
    if (!dialog.open) {
      selected = data.mode;
      changed = false;
      error.hidden = true;
      dialog.showModal();
      render();
      illuminate(event);
    }
    schedule(0);
  }

  function announce(key, text) {
    if (!key || toastKey === key) return;
    // A hidden tab or another modal must not spend the visible tab's notice.
    if (document.hidden || (!dialog.open && document.querySelector("dialog[open]"))) {
      toast.hidden = true;
      return;
    }
    toastKey = key;
    if (dialog.open) return;
    try {
      if (localStorage.getItem("docpin.updatePrompt") === key) return;
      localStorage.setItem("docpin.updatePrompt", key);
    } catch { /* Dedupe within this tab when private browsing disables storage. */ }
    toastStatus.textContent = text;
    toast.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { toast.hidden = true; }, 9000);
  }

  function render(rejoined = false) {
    const phase = data.phase;
    const offer = data.offer;
    const ready = Boolean(offer && (phase === "available" || phase === "restored"));
    const pending = phase === "preparing" || phase === "waiting";
    const restarting = phase === "switching" || (pending && reconnecting && !readerOnline);
    handoff(restarting, data.ticket ? reserveWork : null, syncDraft);
    const locked = reconnecting || phase === "switching" || !data.online;
    // The new API can answer before its update manager is online.
    showingRestart = restarting || ((showingRestart || rejoined) && locked);
    const connecting = showingRestart || reconnecting;
    const status = statusText(data, connecting);
    const active = locked || submitting;
    button.dataset.badge = ready ? "available" : phase === "error" ? "error" : pending ? "pending" : "";
    button.setAttribute("aria-label", ready ? "DocPin updates, new version available" : "DocPin updates");
    find("[data-version]").textContent = "DocPin " + data.version;
    find("[data-checked]").textContent = checkedAt(data.last_checked);
    const linked = (ready || pending) && offer ? offer.version : data.version;
    find("[data-notes]").href = "https://github.com/jlee-ax/docpin/releases/tag/v" + encodeURIComponent(linked);
    stateBox.hidden = !status;
    stateBox.toggleAttribute("data-reconnecting", connecting);
    if (!status && message.textContent) message.textContent = "";
    if (status && (message.textContent !== status[1] || stateBox.dataset.type !== status[0])) {
      stateBox.dataset.type = status[0];
      find("[data-state-icon]").innerHTML = glyph[status[0]];
      message.textContent = status[1];
    }
    const details = find("details");
    details.hidden = !offer || !(pending || ready);
    if (!details.hidden) {
      find("[data-release]").textContent = "DocPin " + offer.version;
      find("code").textContent = offer.zip_sha256;
    } else details.open = false;
    if (!changed) selected = data.mode;
    preference.disabled = active;
    for (const radio of radios) radio.checked = radio.value === selected;
    const actions = changed ? ["discard", "policy"]
      : locked ? ["done"]
      : pending ? ["cancel", "done"]
      : ready ? ["skip", "later", "install"]
      : ["check"];
    for (const el of dialog.querySelectorAll("footer button")) {
      const action = el.dataset.action;
      el.hidden = !actions.includes(action);
      el.disabled = action !== "done" && (active || (action === "check" && phase === "checking"));
    }
    find('[data-action="install"] span').textContent = data.retry ? "Retry update" : "Update";
    if (toast.hasAttribute("data-reconnect-failed")) {
      toast.removeAttribute("data-reconnect-failed");
      toast.querySelector("[data-open]").disabled = false;
      toastStatus.textContent = "";
      toast.hidden = true;
    }
    if (showingRestart) {
      clearTimeout(toastTimer);
      toastKey = null;
      toast.hidden = dialog.open;
      toast.setAttribute("data-reconnecting", "");
      if (toastStatus.textContent !== status[1]) toastStatus.textContent = status[1];
      return;
    }
    if (toast.hasAttribute("data-reconnecting")) {
      toast.removeAttribute("data-reconnecting");
      toast.hidden = true;
      toastStatus.textContent = "";
    }
    if (data.notice === "updated") announce("updated:" + data.version, `DocPin updated to ${data.version}`);
    else if (data.notice === "restored") announce("restored:" + data.version, `Previous version restored: ${data.version}`);
    else if (ready && data.mode === "notify") announce(offer.zip_sha256, `DocPin ${offer.version} is available`);
    else if (data.online && !data.selected && phase === "idle") announce("initial", "Choose how DocPin updates");
    else toast.hidden = true;
  }
  function schedule(delay) {
    clearTimeout(pingTimer);
    if (!sleeping && !reopenRequired) pingTimer = setTimeout(ping, delay);
  }

  function stopWatch() {
    watch?.abort();
    watch = null;
    editorGroup = null;
    retryWatchAt = 0;
  }

  function syncDraft() {
    if (sleeping || reopenRequired) return;
    if (!changed && !hasDraft()) {
      if (watch || retryWatchAt) {
        stopWatch();
        schedule(0);
      }
      return;
    }
    if (watch || Date.now() < retryWatchAt) return;
    const current = watch = new AbortController();
    // Keep real edits protected even in a suspended background tab.
    // While reconnecting, renew busy presence instead of permanently
    // pinning a tab that may already have disappeared.
    holdDraft(data.instance, client, current.signal, group => {
      if (watch !== current) return;
      editorGroup = group;
      retryWatchAt = 0;
      schedule(0);
    })
      .catch(() => {}).finally(() => {
        if (watch !== current) return;
        watch = null;
        editorGroup = null;
        retryWatchAt = Date.now() + 12000;
        schedule(0);
      });
    schedule(0);
  }

  function presence(reserving = false) {
    syncDraft();
    const work = reserving || !!watch || !!retryWatchAt || submitting || busy() || Date.now() - lastInput < 20000;
    return { action: "presence", instance: data.instance, client, busy: work, pinned: false,
      ...(editorGroup ? { group: editorGroup } : {}),
      ticket: data.ticket, sequence: ++sequence };
  }

  // The optional settings endpoint can fail while the original reader is
  // healthy. A different process, even on the same port, is not that reader.
  async function readerHealth() {
    try {
      const response = await fetch("/healthz", { cache: "no-store", signal: AbortSignal.timeout(2500) });
      const health = response.ok && await response.json();
      return health?.ok === true ? health.runtime : null;
    } catch {
      return null;
    }
  }

  // Keep drafts accessible, but never submit them to an unrelated server
  // or to a previous release without this tab's receipt protocol.
  function requireReopen() {
    reopenRequired = true;
    clearTimeout(pingTimer);
    stopWatch();
    handoff(true, null, null, true);
    button.hidden = true;
    dialog.close();
    stateBox.removeAttribute("data-reconnecting");
    stateBox.hidden = true;
    message.textContent = "";
    toast.removeAttribute("data-reconnecting");
    toast.setAttribute("data-reconnect-failed", "");
    toast.querySelector("[data-open]").disabled = true;
    toastStatus.textContent = "Couldn’t reconnect to DocPin. Please reopen the document.";
    toast.hidden = false;
  }

  // This private response can arrive before the reader's first state GET.
  // Pin its installation even when there is no pending update ticket.
  if (data.installation && identify) {
    try { identify(data.installation); } catch { return requireReopen(); }
  }

  async function reserveWork() {
    const instance = data.instance;
    try {
      const next = await request(presence(true));
      return !reopenRequired && next.enabled && next.instance === instance && next.phase !== "switching"
        && (!data.installation || data.installation === next.installation);
    } catch (error) {
      // A rejected reservation is authoritative. On a service outage the
      // request itself still passes the server's restart and ownership gate.
      const available = error.message !== "409" && (await readerHealth())?.instance_id === instance;
      if (reopenRequired || data.instance !== instance || data.phase === "switching") return false;
      readerOnline = available;
      reconnecting = true;
      render();
      schedule(0);
      return available;
    }
  }

  async function ping() {
    if (sleeping || submitting || reopenRequired) return;
    const id = ++serial;
    try {
      const body = reconnecting ? undefined : presence();
      const next = await request(body);
      if (id !== serial || sleeping) return;
      lastBusy = body?.busy;
      if (next.enabled === false || (data.installation && data.installation !== next.installation)) return requireReopen();
      if (!next.enabled) throw new Error("Invalid update response");
      // Keep the mounted reader, PDF viewport, chat and unsent edits intact.
      // A fresh API instance does not imply a new browser session.
      const rejoined = data.instance !== next.instance;
      const lostGroup = next.watch_missing && body?.group && body.group === editorGroup;
      if (rejoined || lostGroup) stopWatch();
      data = next;
      reconnecting = false;
      readerOnline = false;
      button.hidden = false;
      render(rejoined);
      schedule(rejoined || lostGroup || !body ? 0 : dialog.open || data.ticket || data.phase === "preparing" ? 1200 : 12000);
    } catch (error) {
      if (id !== serial || sleeping) return;
      const pending = data.phase === "waiting" || data.phase === "preparing";
      const runtime = (pending || error.message === "404") && error.message !== "409" ? await readerHealth() : null;
      if (id !== serial || sleeping) return;
      if (error.message === "404" && runtime?.instance_id && runtime.instance_id !== data.instance
        && /^0\.1\.\d+$/.test(runtime.version) && Number(runtime.version.split(".")[2]) < 50) return requireReopen();
      readerOnline = pending && runtime?.instance_id === data.instance;
      reconnecting = true;
      render();
      schedule(1800);
    }
  }

  async function perform(action) {
    if (submitting || reopenRequired) return;
    if (["close", "done"].includes(action)) return dialog.close();
    if (action === "discard") {
      changed = false;
      render();
      schedule(0);
      return;
    }
    const body = { action, instance: data.instance, revision: data.revision };
    if (action === "policy") body.mode = selected;
    if (["install", "cancel", "later", "skip"].includes(action)) body.digest = data.offer?.zip_sha256;
    ++serial;
    submitting = true;
    error.hidden = true;
    render();
    try {
      data = await request(body);
      changed = false;
    } catch (e) {
      error.textContent = e.message === "409"
        ? "Settings changed in another window. Check your selection and try again."
        : "Couldn’t confirm this change. Check your connection and try again.";
      error.hidden = false;
      reconnecting = true;
    } finally {
      submitting = false;
      render();
      schedule(0);
    }
  }

  button.addEventListener("click", open);
  toast.querySelector("[data-open]").addEventListener("click", open);
  toast.querySelector("[data-dismiss]").addEventListener("click", () => {
    toast.hidden = true;
    if (data.notice && !toast.hasAttribute("data-reconnect-failed")) void perform("dismiss");
  });
  dialog.addEventListener("close", () => {
    changed = false;
    schedule(0);
    button.focus({ preventScroll: true });
  });
  dialog.addEventListener("change", event => {
    if (event.target.name !== "update-mode") return;
    selected = event.target.value;
    changed = selected !== data.mode;
    render();
    schedule(0);
  });
  dialog.addEventListener("click", event => {
    const action = event.target.closest("[data-action]")?.dataset.action;
    if (action) void perform(action);
    if (event.target === dialog) {
      const r = dialog.getBoundingClientRect();
      if (event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom) dialog.close();
    }
  });

  function activity(event) {
    if (dialog.contains(event.target) || button.contains(event.target) || toast.contains(event.target)) return;
    if (event.type === "input") syncDraft();
    const wasIdle = Date.now() - lastInput >= 20000;
    lastInput = Date.now();
    if (wasIdle || lastBusy === false) schedule(0);
  }
  for (const type of ["pointerdown", "keydown", "input", "wheel"]) {
    document.addEventListener(type, activity, { capture: true, passive: true });
  }
  document.addEventListener("visibilitychange", () => schedule(0));
  document.addEventListener("close", event => {
    if (event.target !== dialog && event.target instanceof HTMLDialogElement) schedule(0);
  }, true);
  window.addEventListener("online", () => schedule(0));
  window.addEventListener("pagehide", () => {
    if (reopenRequired) return;
    sleeping = true;
    stopWatch();
    clearTimeout(pingTimer);
    ++serial;
    request({ action: "leave", instance: data.instance, client }).catch(() => {});
  });
  window.addEventListener("pageshow", () => {
    if (sleeping) client = token();
    sleeping = false;
    schedule(0);
  });
  render();
  schedule(0);
}
