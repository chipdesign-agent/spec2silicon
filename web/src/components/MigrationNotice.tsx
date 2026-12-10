import { Link } from "react-router-dom";

import { useT, useTf } from "../i18n/I18nContext";

export function MigrationNotice({ path }: { path: string }) {
  const t = useT();
  const tf = useTf();
  return (
    <section className="panel empty-state stack">
      <p className="eyebrow">{t("migration.eyebrow")}</p>
      <h1>{t("migration.title")}</h1>
      <p>
        {tf("migration.subtitle", { path })}
      </p>
      <Link className="button button-primary" to="/projects">{t("migration.goToProjects")}</Link>
    </section>
  );
}
