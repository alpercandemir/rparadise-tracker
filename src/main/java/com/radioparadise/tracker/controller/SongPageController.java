package com.radioparadise.tracker.controller;

import com.radioparadise.tracker.model.RadioParadiseChannel;
import com.radioparadise.tracker.model.Song;
import com.radioparadise.tracker.repository.SongRepository;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.Optional;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.io.Resource;
import org.springframework.http.CacheControl;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.util.HtmlUtils;

/**
 * Serves the single-page app at a shareable address per song.
 *
 * <p>Link previews are built by crawlers that do not run JavaScript, so the song's title and
 * cover are written into the page head here. Only stored data is read: a crawler must not
 * trigger the lookups that opening the song details does.
 */
@RestController
public class SongPageController {
    static final String PREVIEW_START = "<!-- link-preview:start -->";
    static final String PREVIEW_END = "<!-- link-preview:end -->";
    private static final MediaType HTML = new MediaType(MediaType.TEXT_HTML, StandardCharsets.UTF_8);

    private final SongRepository songs;
    private final Resource indexPage;

    public SongPageController(SongRepository songs,
                              @Value("classpath:/static/index.html") Resource indexPage) {
        this.songs = songs;
        this.indexPage = indexPage;
    }

    @GetMapping("/song/{id:[0-9]{1,15}}")
    public ResponseEntity<String> songPage(@PathVariable long id) throws IOException {
        if (!indexPage.exists()) {
            return ResponseEntity.notFound().build();
        }
        String page = indexPage.getContentAsString(StandardCharsets.UTF_8);
        Optional<Song> song = songs.findById(id);
        return ResponseEntity.status(song.isPresent() ? HttpStatus.OK : HttpStatus.NOT_FOUND)
                .cacheControl(CacheControl.noCache())
                .contentType(HTML)
                .body(song.map(found -> withPreview(page, found)).orElse(page));
    }

    private static String withPreview(String page, Song song) {
        int start = page.indexOf(PREVIEW_START);
        int end = page.indexOf(PREVIEW_END);
        if (start < 0 || end < start) {
            return page;
        }
        return page.substring(0, start + PREVIEW_START.length()) + previewTags(song) + page.substring(end);
    }

    private static String previewTags(Song song) {
        String title = escape(song.getTitle() + " by " + song.getArtist());
        String description = escape(description(song));
        String tags = """

                <title>%1$s · Radio Paradise Tracker</title>
                <meta name="description" content="%2$s">
                <meta property="og:type" content="music.song">
                <meta property="og:site_name" content="Radio Paradise Tracker (unofficial)">
                <meta property="og:title" content="%1$s">
                <meta property="og:description" content="%2$s">
                <meta name="twitter:card" content="summary">
                """.formatted(title, description);
        if (song.getCoverUrl() == null || !song.getCoverUrl().startsWith("https://")) {
            return tags;
        }
        return tags + "<meta property=\"og:image\" content=\"" + escape(song.getCoverUrl()) + "\">\n";
    }

    private static String description(Song song) {
        String year = song.getYear() == null || song.getYear().isBlank() ? "" : " (" + song.getYear() + ")";
        String mix = RadioParadiseChannel.fromId(song.getChannel()).displayName();
        return "From " + song.getAlbum() + year + ", heard on Radio Paradise's " + mix;
    }

    private static String escape(String text) {
        return HtmlUtils.htmlEscape(text, StandardCharsets.UTF_8.name());
    }
}
