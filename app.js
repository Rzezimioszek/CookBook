/**
 * CookBook - logika aplikacji
 */

// --- Konfiguracja ---
const REPO = 'Rzezimioszek/CookBook';   // właściciel/repozytorium na GitHubie
const BRANCH = 'main';
const GITHUB = `https://github.com/${REPO}`;
const FALLBACK_IMAGE = 'dish.jpeg';
const DESKTOP_QUERY = window.matchMedia('(min-width: 1100px)');
const QUICK_TAG = 'do 30 min';   // filtr wirtualny - po polu `time`, nie po tagach
const QUICK_MINUTES = 30;
const MAX_GITHUB_URL = 2000;
const REDUCED_MOTION = window.matchMedia('(prefers-reduced-motion: reduce)');   // dłuższe adresy GitHub odrzuca albo gubi przy logowaniu

// --- Stan ---
let categories = [];        // [{category, recipes:[...]}] z recipes.json
let allRecipes = [];        // płaska lista z polem `category`
let current = null;         // aktualnie otwarty przepis
// Widok przepisu na telefonie: 'ingredients' | 'preparation' | 'all'.
// Zapamiętujemy tylko wybór „Wszystko” – w trybie zakładek nowy przepis zaczyna się od składników.
const VIEW_KEY = 'recipeView';
const storedView = localStorage.getItem(VIEW_KEY);
let recipeView = storedView === 'all' || (!storedView && localStorage.getItem('mobileLayout') === 'combined')
    ? 'all' : 'ingredients';
let activeTag = null;
let activeCategory = null;
let suggestions = [];       // „Może coś z tego?” – losowane raz, „Losuj” losuje ponownie
let deferredInstallPrompt = null;

// --- Elementy DOM ---
const $ = id => document.getElementById(id);
const recipeList = $('recipeList');
const tagFilter = $('tagFilter');
const searchInput = $('search');
const preview = $('preview');
const previewPanel = $('previewPanel');
const recipeTitle = $('recipeTitle');
const recipeMeta = $('recipeMeta');
const siteTitle = $('siteTitle');
const sidePanel = $('sidePanel');
const homeView = $('homeView');
const drawers = {
    favorites: $('drawerFavorites'),
    shopping: $('drawerShopping'),
    add: $('drawerAdd'),
};
const recipeHero = $('recipeHero');
const moreMenu = $('moreMenu');

// --- Pomocnicze ---
function normalize(text) {
    return (text || '').toLowerCase().replace(/ł/g, 'l')
        .normalize('NFD').replace(/\p{M}/gu, '');
}

function icon(name) {
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('class', 'icon');
    svg.setAttribute('aria-hidden', 'true');
    const use = document.createElementNS('http://www.w3.org/2000/svg', 'use');
    use.setAttribute('href', `#i-${name}`);
    svg.append(use);
    return svg;
}

function el(tag, props = {}, ...children) {
    const node = Object.assign(document.createElement(tag), props);
    children.flat().forEach(c => c != null && node.append(c));
    return node;
}

const storage = {
    get: key => { try { return JSON.parse(localStorage.getItem(key)) || []; } catch { return []; } },
    set: (key, value) => localStorage.setItem(key, JSON.stringify(value)),
};

function toast(message, duration = 2000) {
    document.querySelectorAll('.toast').forEach(old => old.remove());   // jeden komunikat naraz
    const t = el('div', { className: 'toast', textContent: message });
    document.body.append(t);
    setTimeout(() => t.classList.add('show'));
    setTimeout(() => { t.classList.remove('show'); setTimeout(() => t.remove(), 300); }, duration);
}

function stripFrontmatter(md) {
    return md.replace(/^﻿?---\s*\n[\s\S]*?\n---\s*(\n|$)/, '');
}

function recipeUrl(recipe) {
    const url = new URL(window.location.href);
    url.search = '';
    url.searchParams.set('category', recipe.category);
    url.searchParams.set('title', recipe.title);
    return url;
}

// Wpisy w localStorage mogą mieć stare tytuły - zawsze bierzemy aktualne dane z indeksu po ścieżce.
function resolveStored(key) {
    return storage.get(key)
        .map(r => allRecipes.find(x => x.path === r.path))
        .filter(Boolean);
}

// --- Start ---
document.addEventListener('DOMContentLoaded', () => {
    setupEventListeners();
    setupIntersectionObserver();
    setupPwa();
    fetchRecipes();
});

async function fetchRecipes() {
    try {
        const res = await fetch('recipes.json');
        if (!res.ok) throw new Error(res.status);
        categories = await res.json();
        allRecipes = categories.flatMap(c => c.recipes.map(r => ({ ...r, category: c.category })));
        renderRecipeList();
        fillCategorySelects();
        route();
    } catch (err) {
        console.error('Błąd ładowania przepisów:', err);
        recipeList.replaceChildren(el('p', { className: 'error', textContent: 'Błąd ładowania danych.' }));
    }
}

// --- Routing (?category=...&title=...) ---
function findRecipe(category, title) {
    const t = normalize(title);
    const c = normalize(category);
    return allRecipes.find(r => normalize(r.title) === t && normalize(r.category) === c)
        || allRecipes.find(r => normalize(r.title) === t);
}

function route() {
    const params = new URLSearchParams(window.location.search);
    const recipe = params.get('title') && findRecipe(params.get('category'), params.get('title'));
    if (recipe) loadRecipe(recipe, { push: false });
    else showHome();
}

// --- Widok przepisu ---
async function loadRecipe(recipe, { push = true } = {}) {
    let md;
    try {
        const res = await fetch(recipe.path);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        md = stripFrontmatter(await res.text());
    } catch (err) {
        console.error(err);
        toast('Nie udało się wczytać przepisu.');
        return;
    }

    current = recipe;
    document.body.classList.add('recipe-active');
    document.title = `${recipe.title} – CookBook`;
    recipeTitle.textContent = recipe.title;
    const content = formatRecipeContent(marked.parse(md), recipe);
    recipeHero.innerHTML = content.hero;
    recipeHero.hidden = !content.hero;
    preview.innerHTML = content.html;
    const source = recipe.source || content.source;
    renderRecipeMeta(recipe, Portions.enhance(recipe), source);
    Cooking.enhance(recipe);
    Notes.render(recipe);

    homeView.hidden = true;
    previewPanel.hidden = false;
    setNav(null);
    $('editBtn').href = `${GITHUB}/edit/${BRANCH}/${encodeURI(recipe.path)}`;
    $('sourceLink').hidden = !source;
    if (source) $('sourceLink').href = source;
    setView(recipeView === 'all' ? 'all' : 'ingredients', { remember: false });
    closePanels();

    if (push) history.pushState(null, '', recipeUrl(recipe));
    addToRecent(recipe);
    updateFavoriteIcon();
    window.scrollTo({ top: 0, behavior: REDUCED_MOTION.matches ? 'auto' : 'smooth' });
}

function renderRecipeMeta(recipe, portionControl, source) {
    const items = [];
    if (recipe.time) items.push(el('span', { className: 'meta-item' }, icon('clock'), formatMinutes(recipe.time)));
    if (portionControl) items.push(portionControl);
    else if (recipe.servings) items.push(el('span', { className: 'meta-item' }, icon('utensils'), `${recipe.servings} ${portionWord(recipe.servings)}`));
    if (recipe.amount && !recipe.servings) {
        items.push(el('span', { className: 'meta-item muted' }, portionControl ? `(${recipe.amount})` : recipe.amount));
    }
    if (source) {
        let host = 'Źródło';
        try { host = new URL(source).hostname.replace(/^www\./, ''); } catch { /* zostaje „Źródło” */ }
        items.push(el('a', { className: 'meta-item', href: source, target: '_blank', rel: 'noopener' }, icon('external'), host));
    }
    const tags = (recipe.tags || []).map(tag => el('button', {
        className: 'tag', textContent: tag, type: 'button', title: `Pokaż przepisy: ${tag}`,
        onclick: () => { activeCategory = null; searchInput.value = ''; setTag(tag); goHome(); },
    }));
    if (tags.length) items.push(el('span', { className: 'meta-tags' }, tags));
    recipeMeta.replaceChildren(...items);
    recipeMeta.hidden = items.length === 0;
}

function formatMinutes(minutes) {
    const h = Math.floor(minutes / 60), m = minutes % 60;
    return h ? `${h} h${m ? ` ${m} min` : ''}` : `${m} min`;
}

// 1 porcja, 2–4 porcje, 5+ porcji (dla zakresu „4-6” decyduje ostatnia liczba)
function portionWord(value) {
    const n = parseInt(String(value).split(/[-–]/).pop(), 10);
    if (n === 1) return 'porcja';
    const last = n % 10, lastTwo = n % 100;
    return last >= 2 && last <= 4 && (lastTwo < 12 || lastTwo > 14) ? 'porcje' : 'porcji';
}

function formatRecipeContent(html, recipe) {
    const doc = new DOMParser().parseFromString(html, 'text/html');
    let imageHtml = '', ingredients = '', preparation = '';

    // Zdjęcia ze ścieżką względną (zdjecia/x.jpg) są względne do pliku .md, a nie do strony.
    const baseDir = recipe.path.slice(0, recipe.path.lastIndexOf('/') + 1);
    doc.querySelectorAll('img').forEach(img => {
        const src = img.getAttribute('src') || '';
        if (src && !/^([a-z]+:|\/|#)/i.test(src)) img.setAttribute('src', baseDir + src);
    });
    // Link do źródła w nagłówku („# Składniki [link](…)”) albo w osobnym akapicie („[Źródło](…)”)
    // trafia do wiersza z informacjami, a nie do treści.
    let source = null;
    doc.querySelectorAll('h1 a, h2 a, h3 a, h4 a').forEach(a => {
        source = source || a.href;
        a.remove();
    });
    doc.querySelectorAll('body > p').forEach(p => {
        const links = p.querySelectorAll('a');
        if (links.length === 1 && p.textContent.trim() === links[0].textContent.trim()
            && /źródło|zrodlo|przepis|link|source/i.test(links[0].textContent)) {
            source = source || links[0].href;
            p.remove();
        }
    });

    // prepLevel: poziom nagłówka „Przygotowanie”. Głębsze podnagłówki w przygotowaniu
    // („## Krok 1: Przygotuj składniki” pod „# Przygotowanie”) nie wracają do składników.
    let section = 0, prepLevel = 0, hasIngredients = false;

    const ingredientsRe = /składniki|skladniki/i;
    const preparationRe = /przygotowanie|wykonanie|instrukcja/i;

    doc.body.childNodes.forEach(node => {
        if (!imageHtml && node.nodeName === 'P' && node.querySelector('img') && !node.textContent.trim()) {
            imageHtml = node.querySelector('img').outerHTML;
            return;
        }
        if (/^H[1-6]$/.test(node.nodeName)) {
            const text = node.textContent.trim();
            const level = Number(node.nodeName[1]);
            if (ingredientsRe.test(text) && (section !== 2 || level <= prepLevel)) { section = 1; hasIngredients = true; }
            else if (preparationRe.test(text) && section !== 2) { section = 2; prepLevel = level; }
        }
        const outer = node.nodeType === Node.ELEMENT_NODE ? node.outerHTML : node.textContent;
        if (section === 1) ingredients += outer;
        else if (section === 2) preparation += outer;
        else if (node.nodeName === 'UL' && !hasIngredients) { ingredients += outer; section = 1; }
        else preparation += outer;
    });

    if (!imageHtml && recipe.image) imageHtml = el('img', { src: recipe.image, alt: recipe.title }).outerHTML;

    return {
        hero: imageHtml,
        source,
        html: `<div class="recipe-split-layout">
            <section id="tab-ingredients" class="section-ingredients">${ingredients || '<p>Brak składników.</p>'}</section>
            <section id="tab-preparation" class="section-preparation">${preparation || '<p>Brak opisu.</p>'}</section>
        </div>`,
    };
}

// --- Zakładki: Składniki | Przygotowanie | Wszystko (na komputerze obie sekcje są zawsze obok siebie) ---
function setView(view, { remember = true, scroll = false } = {}) {
    recipeView = view;
    if (remember) localStorage.setItem(VIEW_KEY, view === 'all' ? 'all' : 'tabs');
    document.querySelectorAll('#recipeTabs [data-view]').forEach(b => {
        const on = b.dataset.view === view;
        b.classList.toggle('active', on);
        b.setAttribute('aria-selected', on);
    });
    applyView();
    // Po przełączeniu zakładki pokaż jej początek (zakładki są przyklejone u góry).
    if (scroll) {
        const bar = document.querySelector('.recipe-actions-bar');
        const header = document.querySelector('header').offsetHeight;
        const anchor = bar.getBoundingClientRect().bottom + window.scrollY - header;
        if (window.scrollY > anchor) window.scrollTo({ top: anchor, behavior: 'smooth' });
    }
}

function applyView() {
    const sI = $('tab-ingredients');
    const sP = $('tab-preparation');
    if (!sI || !sP) return;
    previewPanel.dataset.view = recipeView;
    const showBoth = DESKTOP_QUERY.matches || recipeView === 'all';
    sI.hidden = !showBoth && recipeView !== 'ingredients';
    sP.hidden = !showBoth && recipeView !== 'preparation';
}

// --- Strona główna ---
/** Tło ze zdjęciem i zapasowym zdjęciem pod spodem (gdy zewnętrzne zdjęcie zniknie, widać domyślne). */
function setBackground(node, image) {
    const layers = [image, FALLBACK_IMAGE].filter(Boolean).map(src => `url("${encodeURI(src)}")`);
    node.style.backgroundImage = [...new Set(layers)].join(', ');
}

function recipeCard(recipe) {
    const image = el('div', { className: 'recipe-image' }, el('h3', { className: 'recipe-title', textContent: recipe.title }));
    setBackground(image, recipe.image);
    const link = el('a', { href: recipeUrl(recipe).search, onclick: e => { e.preventDefault(); loadRecipe(recipe); } }, image);
    return el('div', { className: 'recipe-card' }, link);
}

/** Pozycja listy: miniatura + tytuł + kategoria i czas. */
function resultItem(recipe) {
    const thumb = el('span', { className: 'result-thumb' });
    setBackground(thumb, recipe.image);
    const sub = [recipe.category, recipe.time ? formatMinutes(recipe.time) : null].filter(Boolean).join(' · ');
    return el('li', {}, el('a', {
        className: 'result', href: recipeUrl(recipe).search,
        onclick: e => { e.preventDefault(); loadRecipe(recipe); },
    }, thumb, el('span', { className: 'result-text' },
        el('span', { className: 'result-title', textContent: recipe.title }),
        el('span', { className: 'result-sub', textContent: sub }))));
}

function goHome() {
    if (current || location.search) history.pushState(null, '', location.pathname);
    showHome();
    window.scrollTo({ top: 0 });
}

function showHome() {
    current = null;
    Cooking.leave();
    closePanels();
    document.title = 'CookBook';
    document.body.classList.remove('recipe-active');
    homeView.hidden = false;
    previewPanel.hidden = true;
    setNav('home');
    renderHome();
}

function isFiltering() {
    return Boolean(searchInput.value.trim() || activeTag || activeCategory);
}

function renderHome() {
    renderTagFilter();
    $('searchClear').hidden = !searchInput.value;
    const filtering = isFiltering();
    $('homeResults').hidden = !filtering;
    $('homeSections').hidden = filtering;
    if (filtering) renderResults();
    else renderHomeSections();
}

function renderResults() {
    const results = filteredRecipes();
    $('resultsCount').textContent = results.length
        ? `${results.length} ${results.length === 1 ? 'przepis' : (results.length % 10 >= 2 && results.length % 10 <= 4 && (results.length % 100 < 12 || results.length % 100 > 14)) ? 'przepisy' : 'przepisów'}`
        : 'Nic nie znaleziono. Spróbuj innego słowa albo usuń filtr.';
    $('resultsList').replaceChildren(...results.map(resultItem));
}

function renderHomeSections() {
    const recent = resolveStored('recentRecipes').slice(0, 10);
    $('recentSection').hidden = recent.length === 0;
    $('recentStrip').replaceChildren(...recent.map(recipeCard));

    $('categoryTiles').replaceChildren(...categories.map(cat => {
        // Zdjęcia z repozytorium są pewniejsze niż linki do innych stron.
        const withImage = cat.recipes.find(r => r.image && !/^https?:/.test(r.image)) || cat.recipes.find(r => r.image);
        const tile = el('button', { type: 'button', className: 'category-tile', onclick: () => setCategory(cat.category) },
            el('span', { className: 'category-name', textContent: cat.category }),
            el('span', { className: 'category-count', textContent: `${cat.recipes.length}` }));
        setBackground(tile, withImage?.image);
        return tile;
    }));

    if (suggestions.length === 0) shuffleSuggestions();
    $('suggestedRecipes').replaceChildren(...suggestions.map(recipeCard));
}

function shuffleSuggestions() {
    const pool = allRecipes.filter(r => r.image);
    suggestions = [...(pool.length >= 6 ? pool : allRecipes)].sort(() => Math.random() - 0.5).slice(0, 6);
}

// --- Wyszukiwanie, kategorie i tagi ---
function filteredRecipes() {
    const words = normalize(searchInput.value).split(/\s+/).filter(Boolean);
    return allRecipes
        .filter(r => (!activeCategory || r.category === activeCategory) && matchesTag(r)
            && words.every(w => (r.search || normalize(r.title)).includes(w)))
        .sort((a, b) => a.title.localeCompare(b.title, 'pl'));
}

function matchesTag(recipe) {
    if (!activeTag) return true;
    if (activeTag === QUICK_TAG) return recipe.time > 0 && recipe.time <= QUICK_MINUTES;
    return (recipe.tags || []).includes(activeTag);
}

/** Panel boczny na komputerze: wszystkie przepisy wg kategorii. */
function renderRecipeList() {
    recipeList.replaceChildren(...categories.map(cat => el('details', {},
        el('summary', { textContent: `${cat.category} (${cat.recipes.length})` }),
        el('ul', {}, cat.recipes.map(r => el('li', {}, el('a', {
            href: recipeUrl({ ...r, category: cat.category }).search,
            textContent: r.title,
            onclick: e => { e.preventDefault(); loadRecipe({ ...r, category: cat.category }); },
        })))),
    )));
}

function renderTagFilter() {
    const tags = [...new Set(allRecipes.flatMap(r => r.tags || []))].sort((a, b) => a.localeCompare(b, 'pl'));
    if (allRecipes.some(r => r.time > 0 && r.time <= QUICK_MINUTES)) tags.unshift(QUICK_TAG);
    const chips = [];
    if (activeCategory) {
        chips.push(el('button', {
            type: 'button', className: 'tag active', title: 'Usuń filtr kategorii',
            onclick: () => setCategory(null),
        }, activeCategory, icon('x')));
    }
    tags.forEach(tag => chips.push(el('button', {
        type: 'button', className: `tag${tag === activeTag ? ' active' : ''}`,
        onclick: () => setTag(tag === activeTag ? null : tag),
    }, tag === QUICK_TAG ? icon('clock') : null, tag, tag === activeTag ? icon('x') : null)));
    tagFilter.hidden = chips.length === 0;
    tagFilter.replaceChildren(...chips);
}

function setTag(tag) {
    activeTag = tag;
    renderHome();
}

function setCategory(category) {
    activeCategory = category;
    renderHome();
    window.scrollTo({ top: 0 });
}

// --- Ulubione i ostatnie ---
function addToRecent(recipe) {
    const recent = storage.get('recentRecipes').filter(r => r.path !== recipe.path);
    recent.unshift({ path: recipe.path, title: recipe.title, category: recipe.category });
    storage.set('recentRecipes', recent.slice(0, 20));
}

function isFavorite(recipe) {
    return storage.get('favoriteRecipes').some(r => r.path === recipe.path);
}

function toggleFavorite() {
    if (!current) return;
    let favs = storage.get('favoriteRecipes');
    if (isFavorite(current)) {
        favs = favs.filter(r => r.path !== current.path);
    } else {
        favs.unshift({ path: current.path, title: current.title, category: current.category });
    }
    storage.set('favoriteRecipes', favs);
    updateFavoriteIcon();
    renderFavorites();
    toast(isFavorite(current) ? 'Dodano do ulubionych.' : 'Usunięto z ulubionych.');
}

function updateFavoriteIcon() {
    const fav = Boolean(current && isFavorite(current));
    const btn = $('addFav');
    btn.classList.toggle('on', fav);
    btn.setAttribute('aria-pressed', fav);
    btn.title = fav ? 'Usuń z ulubionych' : 'Dodaj do ulubionych';
}

function renderFavorites() {
    const favs = resolveStored('favoriteRecipes');
    $('favoriteRecipes').replaceChildren(...(favs.length
        ? favs.map(resultItem)
        : [el('li', { className: 'muted empty', textContent: 'Brak ulubionych – stuknij serduszko przy przepisie.' })]));
}

// --- Panele ---
function closeMenu() {
    moreMenu.hidden = true;
    $('moreBtn').setAttribute('aria-expanded', 'false');
}

function closePanels() {
    closeMenu();
    sidePanel.classList.remove('open');
    Object.values(drawers).forEach(d => d.classList.remove('open'));
    setNav(current ? null : 'home');
}

function toggleDrawer(name) {
    const wasOpen = drawers[name].classList.contains('open');
    closePanels();
    if (!wasOpen) {
        drawers[name].classList.add('open');
        drawers[name].scrollTop = 0;
        if (name === 'favorites') renderFavorites();
        setNav(name);
    }
}

/** Podświetla pozycję dolnego paska. */
function setNav(name) {
    document.querySelectorAll('#bottomDock [data-nav]').forEach(b => {
        const on = b.dataset.nav === name;
        b.classList.toggle('active', on);
        if (on) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current');
    });
}

// --- Dodawanie przepisów ---
function fillCategorySelects() {
    document.querySelectorAll('select.category-select').forEach(select => {
        select.replaceChildren(
            ...categories.map(c => el('option', { value: c.category, textContent: c.category })),
            el('option', { value: '__new__', textContent: '➕ Nowa kategoria…' }),
        );
        const newInput = select.parentElement.querySelector('.new-category');
        select.onchange = () => { newInput.hidden = select.value !== '__new__'; };
    });
}

function chosenCategory(form) {
    const select = form.querySelector('select.category-select');
    if (select.value !== '__new__') return select.value;
    return form.querySelector('.new-category').value.trim();
}

function safeFilename(name) {
    return name.replace(/[\\/:*?"<>|#%]/g, ' ').replace(/\s+/g, ' ').trim();
}

function lines(text) {
    return text.split('\n').map(l => l.trim()).filter(Boolean);
}

function buildMarkdown(form) {
    const f = Object.fromEntries(new FormData(form));
    const title = f.title.trim();
    const tags = f.tags.split(',').map(t => t.trim()).filter(Boolean);

    const front = ['---', `tytul: ${title}`];
    if (f.image.trim()) front.push(`zdjecie: ${f.image.trim()}`);
    if (tags.length) front.push(`tagi: [${tags.join(', ')}]`);
    if (f.servings.trim()) front.push(`porcje: ${f.servings.trim()}`);
    if (f.time.trim()) front.push(`czas: ${f.time.trim()}`);
    if (f.source.trim()) front.push(`zrodlo: ${f.source.trim()}`);
    front.push('---', '');

    const body = [];
    if (f.image.trim()) body.push(`![${title}](${f.image.trim()})`, '');
    body.push('# Składniki');
    lines(f.ingredients).forEach(l => body.push(/^(#|[-*] )/.test(l) ? l : `- ${l}`));
    body.push('', '# Przygotowanie');
    lines(f.steps).forEach(l => body.push(/^(#|\d+[.)] )/.test(l) ? l : `1. ${l}`));
    body.push('');

    return front.join('\n') + body.join('\n');
}

function setupAddForms() {
    const importForm = $('importForm');
    const writeForm = $('writeForm');

    importForm.onsubmit = e => {
        e.preventDefault();
        const link = importForm.elements.link.value.trim();
        const category = chosenCategory(importForm);
        if (!category) return toast('Podaj nazwę kategorii.');
        let host = '';
        try { host = new URL(link).hostname.replace(/^www\./, ''); } catch { /* pusty link */ }
        const url = new URL(`${GITHUB}/issues/new`);
        url.searchParams.set('template', 'nowy-przepis.yml');
        url.searchParams.set('title', `[Przepis] ${host || 'nowy przepis'}`);
        url.searchParams.set('link', link);
        url.searchParams.set('kategoria', category);
        window.open(url, '_blank', 'noopener');
    };

    // Szkic formularza zapisywany lokalnie, żeby nic nie zginęło przy przypadkowym zamknięciu.
    const draft = JSON.parse(localStorage.getItem('recipeDraft') || '{}');
    Object.entries(draft).forEach(([k, v]) => {
        if (writeForm.elements[k] && writeForm.elements[k].tagName !== 'SELECT') writeForm.elements[k].value = v;
    });
    writeForm.oninput = () => localStorage.setItem('recipeDraft', JSON.stringify(Object.fromEntries(new FormData(writeForm))));

    writeForm.onsubmit = e => {
        e.preventDefault();
        const category = chosenCategory(writeForm);
        const title = safeFilename(writeForm.elements.title.value);
        if (!category || !title) return toast('Uzupełnij tytuł i kategorię.');
        const path = `przepisy/${safeFilename(category)}/${title}.md`;
        if (allRecipes.some(r => normalize(r.path) === normalize(path))) {
            return toast('Przepis o tym tytule już istnieje w tej kategorii.');
        }
        // GitHub nie przyjmuje długich adresów: ~6 tys. znaków gubi powrót po zalogowaniu,
        // ~7,5 tys. kończy się błędem 500 („Whoops”), a polskie znaki zajmują w adresie po 6 znaków.
        // Krótki przepis przekazujemy w adresie, dłuższy - przez schowek.
        const markdown = buildMarkdown(writeForm);
        const url = new URL(`${GITHUB}/new/${BRANCH}`);
        url.searchParams.set('filename', path);
        const withValue = new URL(url);
        withValue.searchParams.set('value', markdown);

        if (withValue.href.length <= MAX_GITHUB_URL) {
            window.open(withValue, '_blank', 'noopener');
            return;
        }
        // Zapis do schowka musi ruszyć w tym samym kliknięciu, a okno trzeba otworzyć od razu
        // (inaczej przeglądarka je zablokuje).
        navigator.clipboard.writeText(markdown).catch(() => {});
        window.open(url, '_blank', 'noopener');
        toast('Przepis jest w schowku. Na GitHubie przytrzymaj puste pole edytora, wybierz „Wklej” i kliknij „Commit changes”.', 9000);
    };

    $('copyMarkdownBtn').onclick = () => {
        navigator.clipboard.writeText(buildMarkdown(writeForm)).then(() => toast('Skopiowano markdown.'));
    };
    $('clearDraftBtn').onclick = () => {
        writeForm.reset();
        localStorage.removeItem('recipeDraft');
    };
}

// --- Zdarzenia ---
function setupEventListeners() {
    searchInput.oninput = renderHome;
    searchInput.addEventListener('keydown', e => { if (e.key === 'Enter') searchInput.blur(); });
    $('searchClear').onclick = () => { searchInput.value = ''; renderHome(); searchInput.focus(); };
    $('shuffleBtn').onclick = () => { shuffleSuggestions(); renderHomeSections(); };

    $('homeBtn').onclick = () => {
        // Na ekranie głównym drugie stuknięcie czyści wyszukiwanie i filtry.
        if (!current && !Object.values(drawers).some(d => d.classList.contains('open'))) {
            searchInput.value = '';
            activeTag = activeCategory = null;
        }
        goHome();
    };
    $('favoritesBtn').onclick = () => toggleDrawer('favorites');
    $('shoppingBtn').onclick = () => toggleDrawer('shopping');
    $('addBtn').onclick = () => toggleDrawer('add');
    document.querySelectorAll('.drawer-close').forEach(b => b.onclick = closePanels);

    document.querySelectorAll('#recipeTabs [data-view]').forEach(b => {
        b.onclick = () => setView(b.dataset.view, { scroll: true });
    });
    DESKTOP_QUERY.addEventListener('change', applyView);

    $('moreBtn').onclick = e => {
        e.stopPropagation();
        const open = moreMenu.hidden;
        moreMenu.hidden = !open;
        $('moreBtn').setAttribute('aria-expanded', String(open));
    };
    moreMenu.addEventListener('click', () => setTimeout(closeMenu));
    document.addEventListener('click', e => { if (!e.target.closest('.menu-wrap')) closeMenu(); });

    $('exportPdfBtn').onclick = () => window.print();
    $('noteBtn').onclick = () => Notes.edit();
    $('addShoppingBtn').onclick = () => {
        if (!current) return;
        const added = Shopping.addFromRecipe(current);
        toast(added ? `Dodano ${added} ${added === 1 ? 'składnik' : 'składników'} do listy zakupów.` : 'Te składniki już są na liście.');
    };
    $('addFav').onclick = toggleFavorite;
    $('copyTextBtn').onclick = () => navigator.clipboard.writeText(`${recipeTitle.textContent}\n\n${preview.innerText}`)
        .then(() => toast('Skopiowano tekst.'));
    $('copyLinkBtn').onclick = () => {
        const url = window.location.href;
        if (navigator.share) navigator.share({ title: current?.title, url }).catch(() => {});
        else navigator.clipboard.writeText(url).then(() => toast('Skopiowano link.'));
    };

    window.addEventListener('popstate', () => { closePanels(); route(); });
    document.addEventListener('keydown', e => { if (e.key === 'Escape') closePanels(); });

    setupAddForms();
}

function setupIntersectionObserver() {
    new IntersectionObserver(([entry]) => {
        siteTitle.textContent = entry.isIntersecting || !current ? 'CookBook' : current.title;
    }).observe(recipeTitle);
}

// --- PWA: offline + instalacja ---
function setupPwa() {
    if ('serviceWorker' in navigator) {
        navigator.serviceWorker.register('sw.js').catch(err => console.warn('Service worker:', err));
        // Po wdrożeniu nowej wersji: gdy nowy service worker przejmie stronę, przeładuj ją raz,
        // żeby używała nowych plików (nie przy pierwszej instalacji).
        const hadController = Boolean(navigator.serviceWorker.controller);
        let reloaded = false;
        navigator.serviceWorker.addEventListener('controllerchange', () => {
            if (hadController && !reloaded) { reloaded = true; window.location.reload(); }
        });
    }
    const installBtn = $('installBtn');
    window.addEventListener('beforeinstallprompt', e => {
        e.preventDefault();
        deferredInstallPrompt = e;
        installBtn.hidden = false;
    });
    installBtn.onclick = async () => {
        if (!deferredInstallPrompt) return;
        deferredInstallPrompt.prompt();
        await deferredInstallPrompt.userChoice;
        deferredInstallPrompt = null;
        installBtn.hidden = true;
    };
}
