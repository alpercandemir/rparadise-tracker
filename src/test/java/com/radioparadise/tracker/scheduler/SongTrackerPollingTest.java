package com.radioparadise.tracker.scheduler;

import com.radioparadise.tracker.client.RadioParadiseClient;
import com.radioparadise.tracker.dto.RadioParadiseResponse;
import com.radioparadise.tracker.service.SongService;
import io.micrometer.core.instrument.MockClock;
import io.micrometer.core.instrument.simple.SimpleConfig;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import org.junit.jupiter.api.Test;

import java.time.Duration;
import java.util.Optional;

import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/** Radio Paradise publishes when each song ends, so the collector need not ask on every tick. */
class SongTrackerPollingTest {
    private static final Duration TICK = Duration.ofSeconds(30);

    private final MockClock clock = new MockClock();
    private final RadioParadiseClient client = mock(RadioParadiseClient.class);
    private final SongService service = mock(SongService.class);
    private final SongTrackerScheduler scheduler = new SongTrackerScheduler(
            client, service, new SimpleMeterRegistry(SimpleConfig.DEFAULT, clock), "0");

    @Test
    void waitsNinetySecondsWhileALongSongIsPlaying() {
        when(client.getCurrentSong("0")).thenReturn(Optional.of(songEndingIn(Duration.ofMinutes(10))));

        scheduler.trackCurrentSong();
        tick(2);
        verify(client, times(1)).getCurrentSong("0");

        tick(1);
        verify(client, times(2)).getCurrentSong("0");
    }

    @Test
    void asksAgainOnTheFirstTickAfterTheSongEnds() {
        when(client.getCurrentSong("0")).thenReturn(Optional.of(songEndingIn(Duration.ofSeconds(40))));

        scheduler.trackCurrentSong();
        tick(1);
        verify(client, times(1)).getCurrentSong("0");

        tick(1);
        verify(client, times(2)).getCurrentSong("0");
    }

    @Test
    void asksOnEveryTickWhenTheSongIsOverdueOrItsEndIsUnknown() {
        RadioParadiseResponse unknownEnd = songEndingIn(Duration.ofMinutes(10));
        unknownEnd.setDurationMillis(null);
        when(client.getCurrentSong("0")).thenReturn(
                Optional.of(songEndingIn(Duration.ofSeconds(-5))), Optional.of(unknownEnd));

        scheduler.trackCurrentSong();
        tick(2);

        verify(client, times(3)).getCurrentSong("0");
    }

    @Test
    void retriesOnTheNextTickAfterAFailedRequestOrSave() {
        when(client.getCurrentSong("0")).thenReturn(
                Optional.empty(), Optional.of(songEndingIn(Duration.ofMinutes(10))));
        when(service.saveOrUpdateSong(any(), eq("0")))
                .thenThrow(new IllegalStateException("database unavailable"))
                .thenReturn(null);

        scheduler.trackCurrentSong();
        tick(2);
        verify(client, times(3)).getCurrentSong("0");

        tick(1);
        verify(client, times(3)).getCurrentSong("0");
    }

    private void tick(int count) {
        for (int i = 0; i < count; i++) {
            clock.add(TICK);
            scheduler.trackCurrentSong();
        }
    }

    private RadioParadiseResponse songEndingIn(Duration remaining) {
        long duration = Duration.ofMinutes(4).toMillis();
        RadioParadiseResponse song = new RadioParadiseResponse();
        song.setArtist("Artist");
        song.setTitle("Title");
        song.setAlbum("Album");
        song.setDurationMillis(duration);
        song.setPlayTimeMillis(clock.wallTime() + remaining.toMillis() - duration);
        return song;
    }
}
