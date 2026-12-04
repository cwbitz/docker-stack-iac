function normalize(tag, timestamp, record)
    if record["event_type"] == nil and record["seconds"] == nil then
        return -1, timestamp, record
    end

    local job = "snort3"
    local src = record["src_addr"]
    local dst = record["dst_addr"]

    if record["event_type"] ~= nil then
        job = "suricata"
        record["eve_time"] = record["timestamp"]
        src = record["src_ip"]
        dst = record["dest_ip"]
    else
        local seconds = tonumber(record["seconds"])
        if seconds ~= nil then
            local whole = math.floor(seconds)
            local micros = math.floor((seconds - whole) * 1000000)
            record["alert_time"] = os.date("!%Y-%m-%dT%H:%M:%S", whole)
                .. string.format(".%06dZ", micros)
        else
            record["alert_time"] = os.date("!%Y-%m-%dT%H:%M:%SZ")
        end
    end

    record["job"] = job
    record["_src"] = src
    record["_dst"] = dst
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
