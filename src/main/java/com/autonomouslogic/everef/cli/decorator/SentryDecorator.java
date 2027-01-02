package com.autonomouslogic.everef.cli.decorator;

import com.autonomouslogic.commons.concurrent.VirtualThreads;
import com.autonomouslogic.everef.cli.Command;
import com.autonomouslogic.everef.cli.CommandSkippedException;
import io.reactivex.rxjava3.core.Completable;
import io.sentry.Sentry;
import io.sentry.SentryLevel;
import javax.inject.Inject;
import javax.inject.Singleton;
import lombok.NonNull;
import lombok.RequiredArgsConstructor;
import lombok.extern.log4j.Log4j2;

@Singleton
@Log4j2
public class SentryDecorator {
	@Inject
	public SentryDecorator() {}

	public Command decorate(@NonNull Command command) {
		if (!Sentry.isEnabled()) {
			return command;
		}
		return new SentryCommand(command);
	}

	@RequiredArgsConstructor
	private class SentryCommand implements Command {
		private final Command delegate;

		@Override
		public void run() {
			VirtualThreads.checkIsVirtual();
			Completable.fromAction(delegate::run)
					.onErrorResumeNext(e -> {
						if (!(e instanceof CommandSkippedException)) {
							Sentry.captureException(e, scope -> scope.setLevel(SentryLevel.ERROR));
						}
						return Completable.error(e);
					})
					.blockingAwait();
		}

		public String getName() {
			return delegate.getName();
		}
	}
}
