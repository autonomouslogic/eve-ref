package com.autonomouslogic.everef.cli;

/**
 * Thrown by a command that decided not to run. Decorators neither report it as a failure nor as a success.
 */
public class CommandSkippedException extends RuntimeException {
	public CommandSkippedException(String message) {
		super(message);
	}

	public CommandSkippedException(String message, Throwable cause) {
		super(message, cause);
	}
}
