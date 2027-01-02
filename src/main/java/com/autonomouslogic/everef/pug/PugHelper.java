package com.autonomouslogic.everef.pug;

import de.neuland.pug4j.PugEngine;
import java.util.Collections;
import java.util.HashMap;
import java.util.Map;
import javax.inject.Inject;
import javax.inject.Singleton;

/**
 * Wrapper for Pug templating.
 * The {@link PugEngine} is thread-safe, so a single instance is shared.
 */
@Singleton
public class PugHelper {
	private final PugEngine engine;
	private final Map<String, Object> shared;

	@Inject
	protected PugHelper(TemplateLoaderFactory templateLoaderFactory) {
		engine = PugEngine.builder()
				.templateLoader(templateLoaderFactory.create())
				.caching(false)
				.build();
		shared = Map.of("format", new NumberFormats(), "time", new TimeUtil(), "helper", new GenericHelper());
	}

	public byte[] renderTemplate(String templateName, Map<String, Object> model) {
		try {
			var template = engine.getTemplate(templateName);
			return engine.render(template, withShared(model)).getBytes();
		} catch (Exception e) {
			throw new RuntimeException(e);
		}
	}

	private Map<String, Object> withShared(Map<String, Object> model) {
		var variables = new HashMap<>(shared);
		variables.putAll(model == null ? Collections.emptyMap() : model);
		return variables;
	}
}
