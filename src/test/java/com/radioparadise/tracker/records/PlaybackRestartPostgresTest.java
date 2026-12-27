package com.radioparadise.tracker.records;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import com.radioparadise.tracker.RadioParadiseTrackerApplication;
import com.radioparadise.tracker.client.RadioParadiseClient;
import com.radioparadise.tracker.dto.RadioParadiseResponse;
import com.radioparadise.tracker.model.PlaybackEvent;
import com.radioparadise.tracker.repository.PlaybackEventRepository;
import com.radioparadise.tracker.repository.SongRepository;
import com.radioparadise.tracker.scheduler.SongTrackerScheduler;
import com.radioparadise.tracker.service.SongService;
import io.micrometer.core.instrument.MeterRegistry;
import java.util.Optional;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.springframework.boot.WebApplicationType;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.context.ConfigurableApplicationContext;

@EnabledIfEnvironmentVariable(named = "RECORDS_DB_TESTS", matches = "true")
class PlaybackRestartPostgresTest {
    @Test
    void restartRefreshesMetadataWithoutRecountingOngoingPlaysOnAnyChannel() {
        PlaybackEvent firstPlay = recordInitialPlays();
        long mainId = firstPlay.getSong().getId();
        try (var app = startApplication()) {
            var plays = app.getBean(PlaybackEventRepository.class);
            var songs = app.getBean(SongRepository.class);
            var enriched = song("A");
            enriched.setRpSongId(42L);
            enriched.setCover("https://example.org/updated.jpg");
            var collector = collector(app, enriched);
            collector.trackCurrentSong();

            assertThat(plays.count()).isEqualTo(3);
            var main = songs.findById(mainId).orElseThrow();
            assertThat(main.getRpSongId()).isEqualTo(42L);
            assertThat(main.getCoverUrl()).isEqualTo(enriched.getCover());
            assertThat(main.getPlayCount()).isOne();
            assertThat(main.getFirstPlayed()).isEqualTo(firstPlay.getObservedAt());
            assertThat(main.getLastPlayed()).isEqualTo(firstPlay.getObservedAt());

            // Only Mellow changes, from B to A and back to B.
            collector.trackCurrentSong();
            collector.trackCurrentSong();
            assertThat(plays.count()).isEqualTo(5);
            var mellow = plays.findFirstByChannelOrderByObservedAtDescIdDesc("1").orElseThrow();
            assertThat(mellow.getSong().getTitle()).isEqualTo("B");
            assertThat(mellow.getSong().getPlayCount()).isEqualTo(2);
            assertThat(mellow.getSong().getLastPlayed()).isEqualTo(mellow.getObservedAt());
            assertThat(songs.findById(mainId).orElseThrow().getPlayCount()).isOne();
            var rock = plays.findFirstByChannelOrderByObservedAtDescIdDesc("2").orElseThrow();
            assertThat(rock.getSong().getPlayCount()).isOne();
            assertThat(rock.getSong().getRpSongId()).isNull();
        }
    }

    private PlaybackEvent recordInitialPlays() {
        try (var app = startApplication()) {
            var plays = app.getBean(PlaybackEventRepository.class);
            plays.deleteAllInBatch();
            app.getBean(SongRepository.class).deleteAllInBatch();
            collector(app, song("A")).trackCurrentSong();

            assertThat(plays.count()).isEqualTo(3);
            return plays.findFirstByChannelOrderByObservedAtDescIdDesc("0").orElseThrow();
        }
    }

    private ConfigurableApplicationContext startApplication() {
        String url = System.getenv("DB_URL");
        assertThat(url).matches("jdbc:postgresql://127[.]0[.]0[.]1:[0-9]+/records_test");
        // Disable automatic polls. Only the manually driven collector receives synthetic songs.
        return new SpringApplicationBuilder(RadioParadiseTrackerApplication.class)
                .web(WebApplicationType.NONE)
                .run("--spring.datasource.url=" + url, "--radioparadise.api.channels=");
    }

    private SongTrackerScheduler collector(ConfigurableApplicationContext app, RadioParadiseResponse main) {
        var feed = mock(RadioParadiseClient.class);
        when(feed.getCurrentSong("0")).thenReturn(Optional.of(main));
        when(feed.getCurrentSong("1"))
                .thenReturn(Optional.of(song("B")))
                .thenReturn(Optional.of(song("A")))
                .thenReturn(Optional.of(song("B")));
        when(feed.getCurrentSong("2")).thenReturn(Optional.of(song("A")));
        return new SongTrackerScheduler(feed, app.getBean(SongService.class),
                app.getBean(MeterRegistry.class), "0,1,2");
    }

    private RadioParadiseResponse song(String title) {
        var song = new RadioParadiseResponse();
        song.setArtist("Artist");
        song.setTitle(title);
        song.setAlbum("Album");
        return song;
    }
}
