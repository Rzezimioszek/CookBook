/**
 * CookBook - lista zakupów
 *
 * Składniki przepisu (w aktualnie wybranej liczbie porcji) można dodać do listy zakupów.
 * Lista jest zapisana w localStorage, pogrupowana według przepisów, działa offline
 * i można ją udostępnić jako tekst (np. wysłać na WhatsAppie).
 *
 * Udostępnia window.Shopping = { addFromRecipe(recipe), render(), count() }.
 */
(() => {
    const KEY = 'shoppingList';
    const OWN = 'Inne';   // grupa dla pozycji dopisanych ręcznie

    const $ = id => document.getElementById(id);

    function load() {
        try { return JSON.parse(localStorage.getItem(KEY)) || []; } catch { return []; }
    }

    function save(items) {
        localStorage.setItem(KEY, JSON.stringify(items));
        render();
    }

    function newId() {
        return Date.now().toString(36) + Math.random().toString(36).slice(2, 7);
    }

    function clean(text) {
        return text.replace(/⏱\s*/g, '').replace(/\s+/g, ' ').trim();
    }

    /** Dodaje wszystkie składniki widocznego przepisu (bez powtórzeń). Zwraca liczbę dodanych. */
    function addFromRecipe(recipe) {
        const lines = [...document.querySelectorAll('#tab-ingredients li')]
            .filter(li => !li.querySelector('li'))
            .map(li => clean(li.textContent))
            .filter(Boolean);
        const items = load();
        const existing = new Set(items.filter(i => i.group === recipe.title).map(i => i.text));
        const fresh = lines.filter(text => !existing.has(text))
            .map(text => ({ id: newId(), text, group: recipe.title, path: recipe.path, done: false }));
        save([...items, ...fresh]);
        return fresh.length;
    }

    function addOwn(text) {
        text = clean(text);
        if (!text) return;
        save([...load(), { id: newId(), text, group: OWN, done: false }]);
    }

    function toggle(id) {
        save(load().map(i => i.id === id ? { ...i, done: !i.done } : i));
    }

    function remove(id) {
        save(load().filter(i => i.id !== id));
    }

    function removeGroup(group) {
        save(load().filter(i => i.group !== group));
    }

    function count() {
        return load().filter(i => !i.done).length;
    }

    function asText(items) {
        const groups = groupBy(items.filter(i => !i.done));
        return ['🛒 Lista zakupów', ...[...groups].map(([group, list]) =>
            `\n${group}:\n${list.map(i => `- ${i.text}`).join('\n')}`)].join('\n');
    }

    function groupBy(items) {
        const map = new Map();
        items.forEach(i => {
            if (!map.has(i.group)) map.set(i.group, []);
            map.get(i.group).push(i);
        });
        return map;
    }

    async function share() {
        const items = load();
        if (!items.some(i => !i.done)) return window.toast?.('Lista jest pusta.');
        const text = asText(items);
        if (navigator.share) {
            try { await navigator.share({ title: 'Lista zakupów', text }); return; } catch { /* anulowano */ }
        }
        await navigator.clipboard.writeText(text);
        window.toast?.('Skopiowano listę zakupów.');
    }

    function el(tag, props = {}, ...children) {
        const node = Object.assign(document.createElement(tag), props);
        children.flat().forEach(c => c != null && node.append(c));
        return node;
    }

    function render() {
        const items = load();
        const left = items.filter(i => !i.done).length;

        const badge = $('shoppingBadge');
        if (badge) {
            badge.textContent = left;
            badge.hidden = left === 0;
        }

        const container = $('shoppingList');
        if (!container) return;
        $('shoppingActions').hidden = items.length === 0;
        if (items.length === 0) {
            container.replaceChildren(el('p', { className: 'muted', textContent: 'Pusto. Dodaj składniki ikoną wózka przy przepisie albo dopisz coś poniżej.' }));
            return;
        }

        container.replaceChildren(...[...groupBy(items)].map(([group, list]) => el('div', { className: 'shop-group' },
            el('div', { className: 'shop-group-head' },
                el('strong', { textContent: group }),
                el('button', { type: 'button', className: 'shop-x', title: `Usuń „${group}” z listy`, textContent: '✕',
                    onclick: () => removeGroup(group) })),
            el('ul', {}, list.map(item => el('li', { className: item.done ? 'done' : '' },
                el('label', {},
                    el('input', { type: 'checkbox', checked: item.done, onchange: () => toggle(item.id) }),
                    el('span', { textContent: item.text })),
                el('button', { type: 'button', className: 'shop-x', title: 'Usuń', textContent: '✕',
                    onclick: () => remove(item.id) })))),
        )));
    }

    document.addEventListener('DOMContentLoaded', () => {
        $('shoppingAddForm').onsubmit = e => {
            e.preventDefault();
            const input = e.target.elements.item;
            addOwn(input.value);
            input.value = '';
        };
        $('shoppingShareBtn').onclick = share;
        $('shoppingClearDoneBtn').onclick = () => save(load().filter(i => !i.done));
        $('shoppingClearBtn').onclick = () => {
            if (confirm('Usunąć całą listę zakupów?')) save([]);
        };
        // Zmiany z innej karty / okna
        window.addEventListener('storage', e => { if (e.key === KEY) render(); });
        render();
    });

    window.Shopping = { addFromRecipe, render, count };
})();
