package com.radioparadise.tracker.controller;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoMoreInteractions;
import static org.mockito.Mockito.when;

import com.radioparadise.tracker.model.Song;
import com.radioparadise.tracker.repository.SongRepository;
import java.nio.charset.StandardCharsets;
import java.util.Optional;
import org.junit.jupiter.api.Test;
import org.springframework.core.io.ByteArrayResource;
import org.springframework.core.io.ClassPathResource;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.request.MockMvcRequestBuilders;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;

class SongPageControllerTest {
    private static final String INDEX = "<html><head>" + SongPageController.PREVIEW_START
            + "<title>Site default</title>" + SongPageController.PREVIEW_END
            + "<script src=\"/assets/app.js\"></script></head><body></body></html>";

    private final SongRepository songs = mock(SongRepository.class);
    private final SongPageController controller = new SongPageController(
            songs, new ByteArrayResource(INDEX.getBytes(StandardCharsets.UTF_8)));

    @Test
    void replacesTheDefaultPreviewWithTheSongAndKeepsTheApp() throws Exception {
        when(songs.findById(42L)).thenReturn(Optional.of(song().build()));

        var response = controller.songPage(42);

        assertThat(response.getStatusCode()).isEqualTo(HttpStatus.OK);
        assertThat(response.getHeaders().getCacheControl()).isEqualTo("no-cache");
        assertThat(response.getHeaders().getContentType().isCompatibleWith(MediaType.TEXT_HTML)).isTrue();
        assertThat(response.getBody())
                .contains("<title>Jóga by Björk · Radio Paradise Tracker</title>")
                .contains("<meta property=\"og:title\" content=\"Jóga by Björk\">")
                .contains("content=\"From Homogenic (1997), heard on Radio Paradise&#39;s Main Mix\"")
                .contains("<meta property=\"og:image\" content=\"https://img.radioparadise.com/covers/l/1.jpg\">")
                .contains("<script src=\"/assets/app.js\"></script>")
                .doesNotContain("Site default");
        // Crawlers must not start lyrics or catalogue lookups.
        verify(songs).findById(42L);
        verifyNoMoreInteractions(songs);
    }

    @Test
    void escapesMetadataAndOmitsMissingDetails() throws Exception {
        when(songs.findById(1L)).thenReturn(Optional.of(song()
                .title("\"><script>alert(1)</script>").year(null).coverUrl(null).build()));

        String page = controller.songPage(1).getBody();

        assertThat(page).doesNotContain("<script>alert").contains("&quot;&gt;&lt;script&gt;")
                .contains("From Homogenic, heard on").doesNotContain("og:image");
    }

    @Test
    void unknownSongsKeepTheDefaultPageWithANotFoundStatus() throws Exception {
        when(songs.findById(9L)).thenReturn(Optional.empty());

        var response = controller.songPage(9);

        assertThat(response.getStatusCode()).isEqualTo(HttpStatus.NOT_FOUND);
        assertThat(response.getBody()).isEqualTo(INDEX);
    }

    @Test
    void acceptsOnlyNumericIdsAndToleratesAMissingFrontendBuild() throws Exception {
        MockMvc http = MockMvcBuilders.standaloneSetup(controller).build();
        assertThat(http.perform(MockMvcRequestBuilders.get("/song/abc")).andReturn().getResponse().getStatus())
                .isEqualTo(404);

        var withoutBuild = new SongPageController(songs, new ClassPathResource("static/missing.html"));
        assertThat(withoutBuild.songPage(1).getStatusCode()).isEqualTo(HttpStatus.NOT_FOUND);
    }

    private static Song.SongBuilder song() {
        return Song.builder().id(42L).channel("0").artist("Björk").title("Jóga").album("Homogenic")
                .year("1997").coverUrl("https://img.radioparadise.com/covers/l/1.jpg");
    }
}
