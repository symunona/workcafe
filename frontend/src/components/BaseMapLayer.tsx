import { useEffect } from 'react'
import { useMap } from 'react-leaflet'
import L from 'leaflet'
import 'maplibre-gl/dist/maplibre-gl.css'
import '@maplibre/maplibre-gl-leaflet'

const STYLE_URL = 'https://tiles.openfreemap.org/styles/positron'

export function BaseMapLayer() {
  const map = useMap()

  useEffect(() => {
    const layer = L.maplibreGL({ style: STYLE_URL }).addTo(map)
    return () => { layer.remove() }
  }, [map])

  return null
}
