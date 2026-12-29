import { describe, expect, test } from "bun:test";
import { Glob } from "bun";
import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";

const webRoot = resolve(import.meta.dir, "..");
const learningRoot = resolve(webRoot, "components", "Learning");

const service = resolve(webRoot, "services", "learning", "verwaltung.ts");
const kursuebersicht = resolve(learningRoot, "Kursuebersicht.tsx");
const verwaltung = resolve(learningRoot, "Verwaltung.tsx");
const einladung = resolve(learningRoot, "Einladung.tsx");
const einladungPage = resolve(webRoot, "app", "einladung", "[token]", "page.tsx");
const learningPage = resolve(webRoot, "app", "orgs", "[orgslug]", "(withmenu)", "learning", "page.tsx");
const verwaltungPage = resolve(webRoot, "app", "orgs", "[orgslug]", "(withmenu)", "verwaltung", "page.tsx");

const neueDateien = [service, kursuebersicht, verwaltung, einladung, einladungPage, verwaltungPage];

describe("Lernfläche Teil B: Kursübersicht, Einladung, Verwaltung im Web", () => {
  test("legt die Bausteine als eigene Module an", () => {
    for (const file of neueDateien) {
      expect(existsSync(file), `missing ${file}`).toBe(true);
    }
  });

  test("die Lernseite steigt mit der Kursübersicht ein und behält den Browser-Arbeitsplatz", () => {
    const route = readFileSync(learningPage, "utf8");

    expect(route).toContain("Kursuebersicht");
    expect(route).toContain("LearningShell");
  });

  test("übernimmt die festgelegten Texte wörtlich", () => {
    const source = readFileSync(service, "utf8");

    expect(source).not.toContain("kommt in einem späteren Schritt");
    expect(source).toContain("Gruppenfläche öffnen");
    expect(source).toContain("learning/${pfad}");
    expect(source).toContain("anfrage('uebergabe', 'POST'");
  });

  test("Einladungslinks /einladung/<token> erreichen die eigene Seite statt der Anbieter-Weiche", () => {
    const proxy = readFileSync(resolve(webRoot, "proxy.ts"), "utf8");

    expect(proxy).toContain("pathname.startsWith('/einladung/')");
  });

  test("die Verwaltung hat eine eigene Adresse, die alte leitet dorthin", () => {
    const route = readFileSync(learningPage, "utf8");

    expect(route).toContain("redirect(getUriWithOrg(orgslug, '/verwaltung'))");
    expect(readFileSync(verwaltungPage, "utf8")).toContain("VerwaltungSeite");
  });

  test("die zweite Leiste ist weg und kommt nirgends mehr vor", () => {
    const quellen = [...new Glob("{app,components,hooks,lib,services}/**/*.{ts,tsx}").scanSync(webRoot)];

    expect(quellen.length).toBeGreaterThan(500);
    for (const datei of quellen) {
      expect(readFileSync(resolve(webRoot, datei), "utf8").includes("SpaceRail"), datei).toBe(false);
    }
  });

  test("Links und Fehler landen weder im Browser-Speicher noch im Log", () => {
    for (const file of neueDateien) {
      const source = readFileSync(file, "utf8");
      expect(source, file).not.toContain("localStorage");
      expect(source, file).not.toContain("sessionStorage");
      expect(source, file).not.toContain("console.");
    }
  });

  test("das Handy-Menü scrollt, wenn es im Querformat nicht auf den Schirm passt", () => {
    const menue = readFileSync(resolve(webRoot, "components", "Objects", "Menus", "OrgMenu.tsx"), "utf8");

    expect(menue).toMatch(/max-height:\d+rem\)\]:max-h-\[calc\(100dvh-var\(--menue-oben\)\)\]/);
    expect(menue).toMatch(/max-height:\d+rem\)\]:overflow-y-auto/);
  });

  test("Kurse und Startseite nehmen dieselbe ergänzte Liste", () => {
    const seiten = resolve(webRoot, "app", "orgs", "[orgslug]", "(withmenu)");

    for (const file of [resolve(seiten, "home-client.tsx"), resolve(learningRoot, "KursListe.tsx")]) {
      expect(readFileSync(file, "utf8"), file).toContain("useKurskatalog(orgslug)");
    }
  });
});
