package userlog

import (
	"embed"
	"encoding/base64"
	"html"
	"strings"

	"e7m/agent/go-service/pkg/i18n"
	"e7m/agent/go-service/pkg/maafocus"
	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

//go:embed icons/*.png
var icons embed.FS

// Line holds plain text, its semantic style and an optional embedded icon key.
type Line struct {
	Text, Style, Icon string
	Bold              bool
}

// Message is one Focus notification, with lines in display order.
type Message []Line

// Text formats a localized user log line. Escape only at the output boundary.
func Text(key string, args ...any) string { return i18n.T("userlog."+key, args...) }

// Title localizes a task heading without inferring completion from a task status.
func Title(task, key string, success bool) Line {
	label := i18n.T("task." + task + ".label")
	if !success {
		return Line{Text: Text("failed", label), Style: "failure"}
	}
	return Line{Text: Text(key, label), Bold: true}
}

func plain(msg Message) string {
	lines := make([]string, len(msg))
	for i, line := range msg {
		lines[i] = line.Text
	}
	return strings.Join(lines, "\n")
}

func render(msg Message) string {
	// Work on a copy so no encoded data becomes part of business state.
	lines := append(Message(nil), msg...)
	for i, line := range lines {
		if line.Icon != "" {
			icon, _ := icons.ReadFile("icons/" + line.Icon + ".png")
			lines[i].Icon = base64.StdEncoding.EncodeToString(icon)
		}
	}
	const key = "userlog.report"
	out := i18n.RenderHTML(key, map[string]any{"Lines": lines})
	if out == key || strings.TrimSpace(out) == "" {
		return html.EscapeString(plain(msg))
	}
	return out
}

func send(ctx *maa.Context, msg Message) {
	if len(msg) == 0 {
		return
	}
	// RunAction can fail after dispatch, e.g. GetActionDetail. Never replay it.
	maafocus.Print(ctx, render(msg))
}
