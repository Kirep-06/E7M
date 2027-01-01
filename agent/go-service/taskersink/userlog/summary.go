package userlog

import (
	"html"
	"os"
	"path/filepath"
	"runtime"
	"strings"

	"e7m/agent/go-service/pkg/fsutil"
	"e7m/agent/go-service/pkg/i18n"
	"e7m/agent/go-service/pkg/maafocus"
	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

// Line holds plain text, its semantic style and an optional icon key.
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

// MFA resolves log images from resource, MaaFwApp from the project root.
func iconPath(resourceDir, platform, key string) string {
	switch key {
	case "book", "medal", "points":
	default:
		return ""
	}
	path := "userlog/" + key + ".png"
	if info, err := os.Stat(filepath.Join(resourceDir, path)); err != nil || !info.Mode().IsRegular() {
		return ""
	}
	if platform == "android" {
		return "resource/" + path
	}
	return path
}

func render(msg Message) string {
	// Keep the original icon keys for subsequent reports.
	lines := append(Message(nil), msg...)
	for i, line := range lines {
		if line.Icon != "" {
			lines[i].Icon = iconPath(fsutil.InstallPath("resource"), runtime.GOOS, line.Icon)
		}
	}
	const key = "userlog.report"
	out := i18n.RenderHTML(key, map[string]any{"Lines": lines})
	if out == key || strings.TrimSpace(out) == "" {
		return html.EscapeString(plain(msg))
	}
	return out
}

// MFAError marks a single Agent stdout line for MFA's run log before a task stops.
func MFAError(title, detail string) string {
	body := render(Message{
		{Text: "🔴 " + title, Style: "failure"},
		{Text: detail},
	})
	// Keep the plain-text fallback in the same MFA log entry.
	return "error: " + strings.ReplaceAll(body, "\n", "<br>")
}

func send(ctx *maa.Context, msg Message) {
	if len(msg) == 0 {
		return
	}
	// RunAction can fail after dispatch, e.g. GetActionDetail. Never replay it.
	maafocus.Print(ctx, render(msg))
}
