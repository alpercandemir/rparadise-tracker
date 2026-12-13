package com.radioparadise.tracker.controller;

import org.springframework.context.annotation.Configuration;
import org.springframework.http.CacheControl;
import org.springframework.web.servlet.config.annotation.ResourceHandlerRegistry;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;

/**
 * Makes browsers revalidate the single-page app's index.html on every visit.
 *
 * <p>The page names the hashed script and style files of the current build. Without a
 * Cache-Control header, browsers cache it heuristically and can keep showing a previous
 * build (whose asset files no longer exist) after a deploy. The welcome page at "/" is
 * forwarded here, so both URLs get the header. Hashed assets keep the default handling.
 */
@Configuration(proxyBeanMethods = false)
public class IndexPageCacheConfig implements WebMvcConfigurer {
    @Override
    public void addResourceHandlers(ResourceHandlerRegistry registry) {
        registry.addResourceHandler("/index.html")
                .addResourceLocations("classpath:/static/")
                .setCacheControl(CacheControl.noCache());
    }
}
