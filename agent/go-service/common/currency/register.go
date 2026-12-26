// Package currency reads the white digits next to a top-bar currency icon.
package currency

import "e7m/agent/go-service/pkg/maaregister"

// Register makes the numeric recognizer available to Pipeline.
func Register() {
	maaregister.Recognition("CurrencyAmount", &amount{})
}
