function normalize(tag, timestamp, record)
    if record["event_type"] == nil and record["seconds"] == nil then
        return -1, timestamp, record
    end

    local seconds = tonumber(record["seconds"])
    if seconds ~= nil then
        local whole = math.floor(seconds)
        local micros = math.floor((seconds - whole) * 1000000)
        record["alert_time"] = os.date("!%Y-%m-%dT%H:%M:%S", whole)
            .. string.format(".%06dZ", micros)
    else
        record["alert_time"] = os.date("!%Y-%m-%dT%H:%M:%SZ")
    end

    record["job"] = "snort3"
    record["_src"] = record["src_addr"]
    record["_dst"] = record["dst_addr"]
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
