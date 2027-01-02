package com.autonomouslogic.everef.cli.decorator;

import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.verify;

import com.autonomouslogic.commons.concurrent.VirtualThreads;
import com.autonomouslogic.everef.cli.Command;
import com.autonomouslogic.everef.cli.CommandSkippedException;
import com.autonomouslogic.everef.test.DaggerTestComponent;
import io.sentry.Hint;
import io.sentry.Sentry;
import io.sentry.SentryEvent;
import java.util.concurrent.atomic.AtomicReference;
import javax.inject.Inject;
import lombok.SneakyThrows;
import org.jetbrains.annotations.NotNull;
import org.jetbrains.annotations.Nullable;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

@ExtendWith(MockitoExtension.class)
@Timeout(5)
public class SentryDecoratorTest {
	@Mock
	Command testCommand;

	@Inject
	SentryDecorator sentryDecorator;

	AtomicReference<SentryEvent> sentryEvent;

	@BeforeEach
	void before() {
		DaggerTestComponent.builder().build().inject(this);
		sentryEvent = new AtomicReference<>();
		Sentry.init(options -> {
			options.setDsn("https://abc@abc.ingest.us.sentry.io/123");
			options.setBeforeSend((@Nullable SentryEvent event, @NotNull Hint hint) -> {
				sentryEvent.set(event);
				return null;
			});
		});
	}

	@Test
	@SneakyThrows
	void shouldCaptureFailure() {
		doThrow(new RuntimeException("test error message")).when(testCommand).run();
		assertThrows(
				RuntimeException.class,
				() -> VirtualThreads.onVirtualThread(
						() -> sentryDecorator.decorate(testCommand).run()));
		verify(testCommand).run();
		assertNotNull(sentryEvent.get());
	}

	@Test
	@SneakyThrows
	void shouldNotCaptureSkippedRun() {
		doThrow(new CommandSkippedException("skipped")).when(testCommand).run();
		assertThrows(
				CommandSkippedException.class,
				() -> VirtualThreads.onVirtualThread(
						() -> sentryDecorator.decorate(testCommand).run()));
		verify(testCommand).run();
		assertNull(sentryEvent.get());
	}
}
