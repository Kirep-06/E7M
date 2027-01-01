package i18n

import (
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
	"text/template"
)

func TestClientLocaleTags(t *testing.T) {
	for tag, want := range map[string]string{"en": LangEnUS, "zh-CN": LangZhCN, "zh-TW": LangZhTW, "en_US": LangEnUS, "ja-JP": LangJaJP, "ko_kr": LangKoKR, "": DefaultLang} {
		if NormalizeLang(tag) != want {
			t.Errorf("wrong locale for %q", tag)
		}
	}
}

func TestUserlogTemplates(t *testing.T) {
	oldDir, oldMessages, oldFiles, oldTemplates := localeDir, messages, fileCache, templateCache
	t.Cleanup(func() { localeDir, messages, fileCache, templateCache = oldDir, oldMessages, oldFiles, oldTemplates })
	localeDir = filepath.Join("..", "..", "..", "..", "assets", "locales", "go-service")
	fileCache = make(map[string]string)
	templateCache = make(map[string]*template.Template)
	keys := loadMessages(localeDir, DefaultLang)
	fmtToken := regexp.MustCompile(`%[ds%]`)
	for _, lang := range []string{LangZhCN, LangZhTW, LangEnUS, LangJaJP, LangKoKR} {
		raw, err := os.ReadFile(filepath.Join(localeDir, lang+".json"))
		if err != nil {
			t.Fatal(err)
		}
		messages = loadMessages(localeDir, lang)
		for k, v := range keys {
			if !strings.HasPrefix(k, "userlog.") {
				continue
			}
			if !strings.Contains(string(raw), `"`+k+`"`) || messages[k] == "" || strings.Join(fmtToken.FindAllString(v, -1), "") != strings.Join(fmtToken.FindAllString(messages[k], -1), "") {
				t.Errorf("%s missing key or placeholders: %s", lang, k)
			}
		}
		resolution := T("userlog.resolution", 1600, 900, 1280, 720)
		title := "🔴 " + T("userlog.resolutionTitle")
		warning := RenderHTML("userlog.report", map[string]any{"Lines": []map[string]any{
			{"Text": title, "Style": "failure"}, {"Text": resolution},
		}})
		if warning != `<b><span style="color:#e34b4b">`+title+`</span></b><br>`+resolution ||
			!strings.Contains(resolution, "1600×900") || !strings.Contains(resolution, "1280×720") || strings.ContainsAny(warning, "\r\n%") {
			t.Errorf("%s invalid resolution warning: %q", lang, resolution)
		}
		var lines []map[string]any
		for _, item := range []string{"book", "medal", "points", "missing"} {
			icon := ""
			if item != "missing" {
				icon = "userlog/" + item + ".png"
			}
			lines = append(lines, map[string]any{"Text": fmt.Sprintf("%s ×5", T("userlog."+item)), "Icon": icon, "Style": "gain", "Bold": false})
		}
		lines = append(lines, map[string]any{"Text": T("userlog.stage", "<b>&"), "Style": "failure", "Bold": false, "Icon": ""})
		got := RenderHTML("userlog.report", map[string]any{"Lines": lines})
		for _, want := range []string{`<img src="userlog/book.png" width="18" height="18"`, T("userlog.book"), "userlog.missing ×5", "&lt;b&gt;&amp;", "#e34b4b", "#20a464"} {
			if !strings.Contains(got, want) {
				t.Errorf("%s missing %q", lang, want)
			}
		}
		if strings.Count(got, `<img src="userlog/`) != 3 || strings.Count(got, "<br>") != 4 || strings.Contains(got, "\n") {
			t.Error(lang, "layout")
		}
		feedback := RenderHTML("userlog.feedback_hint", map[string]any{"Text": T("userlog.feedback"), "URL": "https://github.com/Kirep-06/E7M/issues"})
		if !strings.Contains(feedback, T("userlog.feedback")) || strings.Count(feedback, "https://github.com/Kirep-06/E7M/issues") != 2 {
			t.Error(lang, "feedback")
		}
	}
}
