import axios from 'axios'

const API_BASE = '/api'

export const radioParadiseAPI = {
    async getDashboard() {
        const response = await axios.get(`${API_BASE}/songs/dashboard`)
        return response.data
    },

    async getSongDetails(id, signal) {
        const response = await axios.get(`${API_BASE}/songs/${id}`, { signal })
        return response.data
    },

    async getCurrentSongs() {
        const response = await axios.get(`${API_BASE}/songs/current`)
        return response.data
    },
    async getRecordsPage(tab, params, signal) {
        const endpoint = tab === 'songs' ? 'songs/library' : `records/${tab === 'plays' ? 'plays' : 'tracks'}`
        const response = await axios.get(`${API_BASE}/${endpoint}`, { params, signal })
        return response.data
    },

    // Get all songs
    async getAllSongs() {
        const response = await axios.get(`${API_BASE}/songs`)
        return response.data
    },

    // Get songs by channel
    async getSongsByChannel(channelId) {
        const response = await axios.get(`${API_BASE}/songs/channel/${channelId}`)
        return response.data
    },

    // Get recent songs
    async getRecentSongs() {
        const response = await axios.get(`${API_BASE}/songs/recent`)
        return response.data
    },

    // Get most played songs
    async getMostPlayedSongs() {
        const response = await axios.get(`${API_BASE}/songs/most-played`)
        return response.data
    }
}

// `tone` is each mix's colour on the dark ground; `short` is used where space is tight
// and `phrase` inside a sentence.
export const CHANNELS = {
    '0': { name: 'Main Mix', short: 'Main', phrase: 'the Main Mix', tone: '#a39dff' },
    '1': { name: 'Mellow Mix', short: 'Mellow', phrase: 'the Mellow Mix', tone: '#5ccfbf' },
    '2': { name: 'RockIt!', short: 'RockIt!', phrase: 'RockIt!', tone: '#ff7fae' }
}

export const RADIO_PARADISE = {
    listen: 'https://radioparadise.com/',
    donate: 'https://radioparadise.com/donate'
}
