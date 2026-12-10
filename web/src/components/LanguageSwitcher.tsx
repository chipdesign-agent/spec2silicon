/**
 * 语言切换器：中英文双语切换。
 */
import { useI18n } from "../i18n/I18nContext";

export function LanguageSwitcher() {
  const { lang, setLang } = useI18n();

  return (
    <div className="lang-switcher" role="group" aria-label="Language">
      <button
        type="button"
        className={`lang-btn${lang === "en" ? " lang-btn-active" : ""}`}
        onClick={() => setLang("en")}
        aria-pressed={lang === "en"}
      >
        EN
      </button>
      <button
        type="button"
        className={`lang-btn${lang === "zh" ? " lang-btn-active" : ""}`}
        onClick={() => setLang("zh")}
        aria-pressed={lang === "zh"}
      >
        中
      </button>
    </div>
  );
}
