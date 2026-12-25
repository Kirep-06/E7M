// Package currency reads the white digits next to a top-bar currency icon.
package currency

import maa "github.com/MaaXYZ/maa-framework-go/v4"

// Register makes the numeric recognizer available to Pipeline.
func Register() {
	maa.AgentServerRegisterCustomRecognition("CurrencyAmount", &amount{})
}
