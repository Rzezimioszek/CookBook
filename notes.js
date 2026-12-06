/**
 * CookBook - notatki do przepisów
 *
 * Własna notatka do przepisu („mniej soli, 50 min wystarczy”), zapisana w localStorage
 * pod ścieżką pliku. Wyświetlana nad treścią przepisu i w widoku krok po kroku.
 *
 * Udostępnia window.Notes = { render(recipe), get(path), edit() }.
 */
(() => {
    const KEY = 'recipeNotes';
    const $ = id => document.getElementById(id);
    let current = null;

    function all() {
        try { return JSON.parse(localStorage.getItem(KEY)) || {}; } catch { return {}; }
    }

    function get(path) {
        return all()[path]?.text || '';
    }

    function set(path, text) {
        const notes = all();
        text = text.trim();
        if (text) notes[path] = { text, updated: new Date().toISOString() };
        else delete notes[path];
        localStorage.setItem(KEY, JSON.stringify(notes));
    }

    function formatDate(iso) {
        try {
            return new Date(iso).toLocaleDateString('pl-PL', { day: 'numeric', month: 'long', year: 'numeric' });
        } catch { return ''; }
    }

    function updateMenuLabel() {
        const label = $('noteBtn')?.querySelector('span');
        if (label) label.textContent = current && get(current.path) ? 'Edytuj notatkę' : 'Dodaj notatkę';
    }

    /** Pokazuje notatkę (albo nic, gdy jej brak). */
    function render(recipe = current) {
        current = recipe;
        const box = $('recipeNote');
        if (!box || !recipe) return;
        const note = all()[recipe.path];
        box.classList.remove('editing');
        box.hidden = !note;
        updateMenuLabel();
        if (!note) return box.replaceChildren();

        const text = Object.assign(document.createElement('p'), { className: 'note-text', textContent: note.text });
        const head = document.createElement('div');
        head.className = 'note-head';
        head.innerHTML = `<svg class="icon" aria-hidden="true"><use href="#i-note"/></svg><strong>Moja notatka</strong>
            <span class="note-date"></span>
            <button type="button" class="link-btn note-edit">Edytuj</button>`;
        head.querySelector('.note-date').textContent = formatDate(note.updated);
        head.querySelector('.note-edit').onclick = edit;
        box.replaceChildren(head, text);
    }

    /** Tryb edycji: pole tekstowe z przyciskami Zapisz / Anuluj / Usuń. */
    function edit() {
        const box = $('recipeNote');
        if (!box || !current) return;
        const existing = get(current.path);
        box.hidden = false;
        box.classList.add('editing');
        box.innerHTML = `
            <label class="note-head" for="noteInput">
                <svg class="icon" aria-hidden="true"><use href="#i-note"/></svg><strong>Moja notatka</strong>
            </label>
            <textarea id="noteInput" rows="3" placeholder="Np. dałem mniej soli, 50 minut wystarczy, następnym razem dodać czosnek…"></textarea>
            <div class="note-actions">
                <button type="button" class="btn btn-primary btn-sm note-save">Zapisz</button>
                <button type="button" class="btn btn-sm note-cancel">Anuluj</button>
                <button type="button" class="link-btn danger note-delete" ${existing ? '' : 'hidden'}>Usuń notatkę</button>
            </div>
            <p class="hint">Notatka zostaje tylko na tym urządzeniu.</p>`;
        const input = box.querySelector('textarea');
        input.value = existing;
        const save = () => {
            set(current.path, input.value);
            render();
            window.toast?.(input.value.trim() ? 'Zapisano notatkę.' : 'Usunięto notatkę.');
        };
        box.querySelector('.note-save').onclick = save;
        box.querySelector('.note-cancel').onclick = () => render();
        box.querySelector('.note-delete').onclick = () => {
            set(current.path, '');
            render();
            window.toast?.('Usunięto notatkę.');
        };
        input.addEventListener('keydown', e => {
            if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) save();
            if (e.key === 'Escape') { e.stopPropagation(); render(); }
        });
        box.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
        input.focus();
    }

    // Zmiany z innej karty / okna
    window.addEventListener('storage', e => { if (e.key === KEY) render(); });

    window.Notes = { render, get, edit };
})();
