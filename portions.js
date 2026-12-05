/**
 * CookBook - przeliczanie porcji
 *
 * Liczby w składnikach („1,5 szklanki”, „400-500 g”, „½ łyżeczki”, „po 1/2 łyżeczki”) są
 * przeliczane według wybranej liczby porcji (gdy przepis ma pole `porcje`) albo mnożnika ×½ … ×4.
 *
 * Nie są przeliczane: procenty („śmietana 18%”), temperatury, liczby w nawiasach
 * („puszka (400 ml)”, „(ok. 100 g każda)”) i liczby sklejone z literami („TM21”).
 *
 * Udostępnia window.Portions = { enhance(recipe, container) }.
 */
(() => {
    const MULTIPLIERS = [0.5, 1, 1.5, 2, 3, 4];
    const FRACTIONS = { '½': 0.5, '¼': 0.25, '¾': 0.75, '⅓': 1 / 3, '⅔': 2 / 3 };
    const NUM = '\\d+(?:[.,]\\d+)?(?:\\/\\d+)?|[½¼¾⅓⅔]';
    // Bez: procentów, stopni i proporcji („¼ objętości”, „2 części”).
    const QTY_RE = new RegExp(
        `(?<![\\p{L}\\d.,/])(${NUM})(?:(\\s*[-–]\\s*)(${NUM}))?(?!\\s*[%°]|[\\d/]|\\s*(?:objętości|części|proporcj))`, 'gu');

    let state = null;   // { recipe, base, value, mode: 'servings' | 'multiplier' }

    function parse(token) {
        if (FRACTIONS[token] != null) return FRACTIONS[token];
        if (token.includes('/')) {
            const [a, b] = token.split('/').map(Number);
            return b ? a / b : NaN;
        }
        return parseFloat(token.replace(',', '.'));
    }

    function format(x) {
        if (x >= 100) return String(Math.round(x / 5) * 5);
        if (x >= 10) return String(Math.round(x));
        const quarter = Math.round(x * 4) / 4;
        if (Math.abs(x - quarter) < 0.04) {
            const whole = Math.floor(quarter), frac = quarter - whole;
            const sign = { 0.25: '¼', 0.5: '½', 0.75: '¾' }[frac];
            if (sign) return whole ? `${whole}${sign}` : sign;
            return String(quarter);
        }
        const third = Math.round(x * 3) / 3;
        if (x < 1 && Math.abs(x - third) < 0.02) return third < 0.5 ? '⅓' : '⅔';
        return String(Math.round(x * 10) / 10).replace('.', ',');
    }

    /** Owija liczby w składnikach w <span class="qty" data-a data-b>. */
    function wrapQuantities(root) {
        const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
            acceptNode: n => n.parentElement.closest('h1, h2, h3, h4, h5, h6, a, button, .qty')
                ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT,
        });
        const nodes = [];
        while (walker.nextNode()) nodes.push(walker.currentNode);

        let count = 0;
        nodes.forEach(node => {
            const text = node.nodeValue;
            const frag = document.createDocumentFragment();
            let last = 0;
            for (const m of text.matchAll(QTY_RE)) {
                // Liczby w nawiasach zwykle opisują opakowanie lub sztukę - nie przeliczamy.
                const before = text.slice(0, m.index);
                if ((before.match(/\(/g) || []).length > (before.match(/\)/g) || []).length) continue;
                const a = parse(m[1]), b = m[3] != null ? parse(m[3]) : null;
                if (!Number.isFinite(a) || (b != null && !Number.isFinite(b))) continue;
                frag.append(text.slice(last, m.index));
                const span = document.createElement('span');
                span.className = 'qty';
                span.dataset.a = a;
                if (b != null) { span.dataset.b = b; span.dataset.sep = m[2]; }
                span.textContent = m[0];
                span.dataset.orig = m[0];
                frag.append(span);
                last = m.index + m[0].length;
                count++;
            }
            if (last === 0) return;
            frag.append(text.slice(last));
            node.replaceWith(frag);
        });
        return count;
    }

    function factor() {
        if (!state) return 1;
        return state.mode === 'servings' ? state.value / state.base : state.value;
    }

    function applyScale(root) {
        const f = factor();
        root.querySelectorAll('.qty').forEach(span => {
            span.classList.toggle('scaled', f !== 1);
            if (f === 1) { span.textContent = span.dataset.orig; return; }   // oryginalny zapis
            const a = Number(span.dataset.a);
            let text = format(a * f);
            if (span.dataset.b != null) text += span.dataset.sep + format(Number(span.dataset.b) * f);
            span.textContent = text;
        });
    }

    function portionWord(n) {
        if (n === 1) return 'porcja';
        const last = n % 10, lastTwo = n % 100;
        return last >= 2 && last <= 4 && (lastTwo < 12 || lastTwo > 14) ? 'porcje' : 'porcji';
    }

    function label() {
        if (state.mode === 'servings') return `${state.value} ${portionWord(state.value)}`;
        return state.value === 1 ? 'Ilość ×1' : `Ilość ×${format(state.value)}`;
    }

    function step(dir) {
        if (state.mode === 'servings') {
            state.value = Math.max(1, Math.min(99, state.value + dir));
        } else {
            const i = MULTIPLIERS.indexOf(state.value) + dir;
            state.value = MULTIPLIERS[Math.max(0, Math.min(MULTIPLIERS.length - 1, i))];
        }
        render();
    }

    function render() {
        const control = document.getElementById('portionControl');
        control.querySelector('.portion-value').textContent = label();
        control.querySelector('[data-dir="-1"]').disabled =
            state.mode === 'servings' ? state.value <= 1 : state.value === MULTIPLIERS[0];
        control.querySelector('[data-dir="1"]').disabled =
            state.mode === 'multiplier' && state.value === MULTIPLIERS[MULTIPLIERS.length - 1];
        const reset = control.querySelector('.portion-reset');
        reset.hidden = factor() === 1;
        applyScale(document.getElementById('tab-ingredients'));
    }

    /** Wywoływane po wyrenderowaniu przepisu. Zwraca element kontrolki (albo null, gdy brak liczb). */
    function enhance(recipe) {
        const root = document.getElementById('tab-ingredients');
        state = null;
        if (!root || wrapQuantities(root) === 0) return null;

        const base = parseInt(String(recipe.servings || '').split(/[-–]/)[0], 10);
        state = base > 0
            ? { recipe, base, value: base, mode: 'servings' }
            : { recipe, base: 1, value: 1, mode: 'multiplier' };

        const control = document.createElement('span');
        control.id = 'portionControl';
        control.className = 'portion-control meta-item';
        control.innerHTML = `
            <svg class="icon" aria-hidden="true"><use href="#i-utensils"/></svg>
            <button type="button" class="portion-btn" data-dir="-1" aria-label="Mniej">−</button>
            <span class="portion-value" aria-live="polite"></span>
            <button type="button" class="portion-btn" data-dir="1" aria-label="Więcej">+</button>
            <button type="button" class="portion-reset" title="Przywróć oryginalne ilości" hidden><svg class="icon"><use href="#i-reset"/></svg></button>`;
        control.querySelectorAll('.portion-btn').forEach(b => b.onclick = () => step(Number(b.dataset.dir)));
        control.querySelector('.portion-reset').onclick = () => {
            state.value = state.mode === 'servings' ? state.base : 1;
            render();
        };
        // render() szuka kontrolki po id - wywołujemy po wstawieniu do DOM.
        queueMicrotask(render);
        return control;
    }

    window.Portions = { enhance, format, parse };
})();
