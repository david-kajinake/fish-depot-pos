import { apiFetch, getAccessToken } from './session.js';

const THEME_STORAGE_KEY = 'fish_depot.theme';
const FONT_FAMILIES = {
    "'Inter', sans-serif": "'Inter', sans-serif",
    "'Roboto', sans-serif": "'Roboto', sans-serif",
    "'Open Sans', sans-serif": "'Open Sans', sans-serif",
    "'monospace'": "monospace",
};
const FONT_SIZES = {
    smaller: '14px',
    small: '15px',
    medium: '16px',
    large: '17px',
    larger: '18px',
};

export function applyUserSettings(settings = {}) {
    const theme = settings.theme === 'dark' ? 'dark' : 'light';
    const fontFamily = FONT_FAMILIES[settings.font_family] || FONT_FAMILIES["'Inter', sans-serif"];
    const fontSize = FONT_SIZES[settings.font_size] || FONT_SIZES.medium;

    document.documentElement.dataset.theme = theme;
    document.documentElement.style.setProperty('--user-font-family', fontFamily);
    document.documentElement.style.setProperty('--user-font-size', fontSize);
    localStorage.setItem(THEME_STORAGE_KEY, theme);
    document.dispatchEvent(new CustomEvent('fish-depot:user-settings-applied', {
        detail: { theme, fontFamily: settings.font_family || "'Inter', sans-serif", fontSize: settings.font_size || 'medium' },
    }));
}

async function loadUserSettings() {
    // The login page is unauthenticated and deliberately has no personal
    // preference request. The cached theme in base.html is its only fallback.
    if (!getAccessToken() || document.getElementById('login-form')) return;

    try {
        const response = await apiFetch('/api/settings/user/me/');
        if (response.ok) applyUserSettings(await response.json());
    } catch (error) {
        console.warn('Unable to load display preferences.', error);
    }
}

window.addEventListener('userSettingsUpdated', (event) => applyUserSettings(event.detail));
document.addEventListener('DOMContentLoaded', loadUserSettings);
