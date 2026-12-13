package com.radioparadise.tracker.controller;

import static org.assertj.core.api.Assertions.assertThat;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.EnableAutoConfiguration;
import org.springframework.boot.jdbc.autoconfigure.DataSourceAutoConfiguration;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.context.TestComponent;
import org.springframework.context.annotation.Configuration;
import org.springframework.context.annotation.Import;
import org.springframework.http.ResponseEntity;
import org.springframework.web.client.RestClient;

@SpringBootTest(classes = IndexPageCacheHttpTest.TestApplication.class,
        webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
class IndexPageCacheHttpTest {
    @Value("${local.server.port}")
    private int port;

    @Test
    void welcomePageAndIndexAlwaysRevalidate() {
        ResponseEntity<String> root = get("/");
        ResponseEntity<String> index = get("/index.html");

        assertThat(root.getBody()).contains("Index cache test");
        assertThat(root.getHeaders().getCacheControl()).isEqualTo("no-cache");
        assertThat(index.getBody()).contains("Index cache test");
        assertThat(index.getHeaders().getCacheControl()).isEqualTo("no-cache");
    }

    @Test
    void hashedAssetsKeepDefaultCaching() {
        ResponseEntity<String> asset = get("/assets/index-cache-test.js");

        assertThat(asset.getStatusCode().is2xxSuccessful()).isTrue();
        assertThat(asset.getHeaders().getCacheControl()).isNull();
    }

    private ResponseEntity<String> get(String path) {
        return RestClient.create().get().uri("http://localhost:" + port + path)
                .retrieve().toEntity(String.class);
    }

    @Configuration(proxyBeanMethods = false)
    @TestComponent
    @EnableAutoConfiguration(exclude = DataSourceAutoConfiguration.class)
    @Import(IndexPageCacheConfig.class)
    static class TestApplication {
    }
}
