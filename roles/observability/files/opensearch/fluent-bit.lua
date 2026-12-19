function normalize(tag, timestamp, record)
    if record["event_type"] == nil then
        return -1, timestamp, record
    end

    if record["eve_time"] == nil then
        record["eve_time"] = record["timestamp"] or os.date("!%Y-%m-%dT%H:%M:%SZ")
    end
    record["job"] = "suricata"
    record["host"] = record["host"] or "router"
    record["_src"] = record["src_ip"]
    record["_dst"] = record["dest_ip"]
    record["timestamp"] = os.date("!%Y-%m-%dT%H:%M:%SZ")
    return 1, timestamp, record
end

function finalize(tag, timestamp, record)
    local lat = tonumber(record["src_geo_latitude"])
    local lon = tonumber(record["src_geo_longitude"])
    if lat ~= nil and lon ~= nil then
        record["src_geo_latitude"] = lat
        record["src_geo_longitude"] = lon
        record["src_geo_location"] = { lat = lat, lon = lon }
    else
        record["src_geo_country"] = nil
        record["src_geo_latitude"] = nil
        record["src_geo_longitude"] = nil
    end

    lat = tonumber(record["dest_geo_latitude"])
    lon = tonumber(record["dest_geo_longitude"])
    if lat ~= nil and lon ~= nil then
        record["dest_geo_latitude"] = lat
        record["dest_geo_longitude"] = lon
        record["dest_geo_location"] = { lat = lat, lon = lon }
    else
        record["dest_geo_country"] = nil
        record["dest_geo_latitude"] = nil
        record["dest_geo_longitude"] = nil
    end

    record["_src"] = nil
    record["_dst"] = nil
    return 1, timestamp, record
end
