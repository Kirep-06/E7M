package aspectratio

import (
	"strings"
	"testing"

	"e7m/agent/go-service/pkg/pienv"
)

func TestResolutionWarningRouting(t *testing.T) {
	for _, client := range []string{"MFAAvalonia", "MaaFwApp", ""} {
		line := resolutionWarning(client, pienv.ControllerKindAdb, 1600, 900)
		if client == "MFAAvalonia" && (!strings.Contains(line, "🔴 ") || strings.Count(line, "<br>") != 1) {
			t.Errorf("expected a two-line resolution error: %q", line)
		}
		if strings.HasPrefix(line, "error: ") != (client == "MFAAvalonia") || strings.ContainsAny(line, "\r\n") {
			t.Errorf("unexpected warning for %q: %q", client, line)
		}
	}
}
