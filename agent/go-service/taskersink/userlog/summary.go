package userlog

import (
	"embed"
	"encoding/base64"
	"fmt"
	"html"
	"strings"
	"time"

	"e7m/agent/go-service/pkg/i18n"
)

//go:embed icons/*.png
var icons embed.FS

// Fixed packs in the shop purchase dialogs. Count only a confirmed sold row.
var products = [...]struct {
	payment, key string
	quantity     int
}{
	{"__SecretShopBookPay", "book", 5},
	{"__SecretShopMedalPay", "medal", 50},
	{"__SecretShopPointsPay", "points", 50},
}

func text(key string, args ...any) string {
	return html.EscapeString(i18n.T("userlog."+key, args...))
}
func progress(s string) string { return `<span style="color:#3598db">` + s + "</span>" }
func gain(s string) string     { return `<span style="color:#20a464">` + s + "</span>" }
func warn(s string) string     { return `<span style="color:#ef9028">` + s + "</span>" }
func failure(s string) string  { return `<b style="color:#e34b4b">` + s + "</b>" }

func (r *report) score() string { return text("score", r.wins+r.losses, r.wins, r.losses) }

func (r *report) summary(ok, cancelled bool, now time.Time) string {
	label := i18n.T("task." + r.name + ".label")
	title := text("done", label)
	switch {
	case cancelled:
		title = warn(text("cancel", label))
	case !ok:
		title = failure(text("failed", label))
	case r.red:
		title = warn(text("red"))
	case r.name == "AndroidOpenGame":
		return text("lobby")
	case r.name == "CloseGame":
		return text("closed")
	case r.name == "ArenaNpc" || r.name == "ArenaPvp" || r.name == "EpisodePush" || r.name == "SecretShop" && r.refreshed < r.limit:
		title = text("end", label)
	}
	lines := []string{"<b>" + title + "</b>"}
	switch r.name {
	case "SecretShop":
		if r.limit > 0 {
			lines = append(lines, progress(text("total", r.refreshed, r.limit, r.refreshed*100/r.limit)))
		} else {
			lines = append(lines, text("refresh", r.refreshed))
		}
		if r.items != [3]int{} {
			lines = append(lines, "<b>"+text("items")+"</b>")
			for i, n := range r.items {
				if n == 0 {
					continue
				}
				key := products[i].key
				icon, _ := icons.ReadFile("icons/" + key + ".png")
				lines = append(lines, fmt.Sprintf(`<img src="data:image/png;base64,%s" width="16" height="16" alt=""> %s ×%d`, base64.StdEncoding.EncodeToString(icon), text(key), n))
			}
		}
	case "ArenaNpc", "ArenaPvp":
		lines = append(lines, r.score())
	case "EpisodePush":
		lines = append(lines, text("pushed", r.completed))
		if r.stage != "" {
			lines = append(lines, text("stage", r.stage))
		}
	case "ArtenaForge":
		if r.started > 0 {
			seconds := max(now.UnixMilli()-r.started, 0) / 1000
			lines = append(lines, text("duration", seconds/60, seconds%60))
		}
	}
	return strings.Join(lines, "<br>")
}
