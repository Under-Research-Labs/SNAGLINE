An enabled loop-cycle period band whose minimum exceeds its maximum is now
rejected at `Config` construction, instead of letting `LoopDetector` raise its
effective maximum to the minimum and scan periods above the configured maximum.
